"""Build the signing and encryption (SIG) cases of the TEEF conformance suite.

Run from the repository root:

    python conformance/tools/build_sig_cases.py             # build the cases
    python conformance/tools/build_sig_cases.py --new-keys  # generate test keys

Requires joserfc (see requirements.txt). Without flags, the script writes the
input files and case.json of the signed and encrypted cases into
conformance/0.1.0/. PS256 and RSA-OAEP are randomised, so every run produces
different but equally valid bytes. Rebuild only when a case changes.

--new-keys generates the test keys in conformance/keys/. The keys are generated
once and committed, because cases built from them depend on the exact key
material. The command refuses to overwrite existing key files unless --force is
given.

The private parts of these keys are public. Never use them for real packages.
"""
import argparse
import json
import pathlib
import sys

from typing import Callable

from joserfc import jwe, jws
from joserfc.jwk import RSAKey

import build_archives
from build_archives import Entry

CASES = build_archives.CASES
KEYS = pathlib.Path(__file__).resolve().parent.parent / "keys"
KEY_BITS = 3072

# file stem -> (kid, use)
PRIVATE_KEYS = {
    "publisher-signing": ("example-publisher-sign-1", "sig"),
    "other-signing": ("example-other-sign-1", "sig"),
    "recipient-encryption": ("example-recipient-enc-1", "enc"),
    "other-recipient": ("example-other-recipient-1", "enc"),
}
JWKS_FILE = KEYS / "trusted-publishers.jwks"
JWK_FILE = KEYS / "recipient-encryption.jwk"


def write_text(path: pathlib.Path, text: str) -> None:
    """Write with LF line endings; conformance files are stored byte-for-byte."""
    path.write_bytes(text.encode("utf-8"))


def dump_json(obj) -> str:
    return json.dumps(obj, indent=2) + "\n"


def new_keys(force: bool = False) -> None:
    targets = [KEYS / f"{stem}.pem" for stem in PRIVATE_KEYS] + [JWKS_FILE, JWK_FILE]
    existing = [p.name for p in targets if p.exists()]
    if existing and not force:
        raise SystemExit(
            "refusing to overwrite existing key files (use --force): " + ", ".join(existing)
        )
    KEYS.mkdir(exist_ok=True)
    generated = {}
    for stem, (kid, use) in PRIVATE_KEYS.items():
        key = RSAKey.generate_key(KEY_BITS, parameters={"kid": kid, "use": use}, private=True)
        pem = key.as_pem(private=True)
        write_text(KEYS / f"{stem}.pem", pem.decode("ascii").replace("\r\n", "\n"))
        generated[stem] = key
    write_text(JWKS_FILE, dump_json({"keys": [generated["publisher-signing"].as_dict(private=False)]}))
    write_text(JWK_FILE, dump_json(generated["recipient-encryption"].as_dict(private=False)))
    print(f"wrote {len(targets)} key files to {KEYS}")


def load_key(stem: str) -> RSAKey:
    kid = PRIVATE_KEYS[stem][0]
    return RSAKey.import_key((KEYS / f"{stem}.pem").read_bytes(), parameters={"kid": kid})


def sign(manifest: bytes, key: RSAKey, header: dict) -> str:
    """Detached compact JWS over the manifest bytes."""
    compact = jws.serialize_compact(header, manifest, key, algorithms=[header["alg"]])
    return jws.detach_content(compact)


def encrypt(zip_bytes: bytes, key: RSAKey, header: dict) -> str:
    return jwe.encrypt_compact(header, zip_bytes, key, algorithms=[header["alg"], header["enc"]])


MANIFEST = build_archives.MINIMAL
JWS_HEADER = {"alg": "PS256", "kid": "example-publisher-sign-1"}
JWE_HEADER = {"alg": "RSA-OAEP-256", "enc": "A256GCM", "cty": "application/zip",
              "kid": "example-recipient-enc-1"}


def zip_of(*entries: Entry) -> bytes:
    return build_archives.build("sig", list(entries))


def signed_zip(manifest: bytes = MANIFEST, key_stem: str = "publisher-signing",
               header: dict = JWS_HEADER) -> bytes:
    token = sign(manifest, load_key(key_stem), header)
    return zip_of(Entry("manifest.json", manifest), Entry("manifest.jws", token.encode("ascii")))


def unsigned_zip() -> bytes:
    return zip_of(Entry("manifest.json", MANIFEST))


def jwe_file(zip_bytes: bytes, header: dict = JWE_HEADER,
             key_stem: str = "recipient-encryption") -> dict:
    return {"package.jwe": encrypt(zip_bytes, load_key(key_stem), header).encode("ascii")}


def without(header: dict, name: str) -> dict:
    return {k: v for k, v in header.items() if k != name}


def tampered_jwe() -> dict:
    parts = jwe_file(unsigned_zip())["package.jwe"].decode("ascii").split(".")
    ct = parts[3]
    i = len(ct) // 2
    parts[3] = ct[:i] + ("B" if ct[i] == "A" else "A") + ct[i + 1:]
    return {"package.jwe": ".".join(parts).encode("ascii")}


def attached_jws() -> dict:
    token = jws.serialize_compact(JWS_HEADER, MANIFEST, load_key("publisher-signing"),
                                  algorithms=["PS256"])
    return {"package.zip": zip_of(Entry("manifest.json", MANIFEST),
                                  Entry("manifest.jws", token.encode("ascii")))}


def altered_manifest() -> dict:
    token = sign(MANIFEST, load_key("publisher-signing"), JWS_HEADER)
    altered = MANIFEST.replace(b"reviewed each year", b"reviewed every year")
    assert altered != MANIFEST
    return {"package.zip": zip_of(Entry("manifest.json", altered),
                                  Entry("manifest.jws", token.encode("ascii")))}


def invalid_inner() -> dict:
    declared = b"Example evidence file.\n"
    manifest = build_archives.manifest_with_files({"evidence/data.txt": declared})
    inner = zip_of(Entry("manifest.json", manifest), Entry("evidence/", b""),
                   Entry("evidence/data.txt", b"Example evidence file!\n"))
    return jwe_file(inner)


SIG_CASES: dict[str, Callable[[], dict[str, bytes]]] = {
    "valid-signed-package": lambda: {"package.zip": signed_zip()},
    "valid-encrypted-package": lambda: jwe_file(unsigned_zip()),
    "valid-encrypted-signed-package": lambda: jwe_file(signed_zip()),
    "sig-03-wrong-enc": lambda: jwe_file(unsigned_zip(), dict(JWE_HEADER, enc="A128GCM")),
    "sig-03-missing-cty": lambda: jwe_file(unsigned_zip(), without(JWE_HEADER, "cty")),
    "sig-04-wrong-recipient": lambda: jwe_file(unsigned_zip(), key_stem="other-recipient"),
    "sig-04-tampered-ciphertext": tampered_jwe,
    "sig-05-invalid-inner-package": invalid_inner,
    "sig-06-attached-payload": attached_jws,
    "sig-07-wrong-algorithm": lambda: {
        "package.zip": signed_zip(header=dict(JWS_HEADER, alg="RS256"))},
    "sig-07-missing-kid": lambda: {"package.zip": signed_zip(header=without(JWS_HEADER, "kid"))},
    "sig-08-untrusted-key": lambda: {"package.zip": signed_zip(
        key_stem="other-signing", header=dict(JWS_HEADER, kid="example-other-sign-1"))},
    "sig-12-manifest-altered": altered_manifest,
    "sig-13-signature-missing": lambda: {"package.zip": unsigned_zip()},
}

TRUSTED = "../../keys/trusted-publishers.jwks"
DECRYPT = {"decryptionKey": "../../keys/recipient-encryption.pem",
           "decryptionKeyId": "example-recipient-enc-1"}

# name -> (description, input, context, rule or None for valid)
CASE_META = {
    "valid-signed-package": (
        "A ZIP package with a detached JWS over the manifest, signed by a trusted publisher key.",
        "package.zip", {"trustedKeys": TRUSTED}, None),
    "valid-encrypted-package": (
        "An unsigned ZIP package wrapped in a compact JWE for the recipient.",
        "package.jwe", dict(DECRYPT), None),
    "valid-encrypted-signed-package": (
        "A signed ZIP package wrapped in a compact JWE, where the recipient requires a signature.",
        "package.jwe", dict(DECRYPT, trustedKeys=TRUSTED, requireSignature=True), None),
    "sig-03-wrong-enc": (
        "The JWE protected header names enc A128GCM instead of A256GCM.",
        "package.jwe", dict(DECRYPT), "TEEF-SIG-03"),
    "sig-03-missing-cty": (
        "The JWE protected header has no cty header.",
        "package.jwe", dict(DECRYPT), "TEEF-SIG-03"),
    "sig-04-wrong-recipient": (
        "The JWE is encrypted for a different recipient key, so the recipient cannot decrypt it.",
        "package.jwe", dict(DECRYPT), "TEEF-SIG-04"),
    "sig-04-tampered-ciphertext": (
        "One ciphertext character of the JWE was changed, so authentication fails.",
        "package.jwe", dict(DECRYPT), "TEEF-SIG-04"),
    "sig-05-invalid-inner-package": (
        "The JWE decrypts to a ZIP package in which a declared file does not match its digest.",
        "package.jwe", dict(DECRYPT), "TEEF-EV-11"),
    "sig-06-attached-payload": (
        "The manifest.jws keeps the payload segment instead of being detached.",
        "package.zip", {"trustedKeys": TRUSTED}, "TEEF-SIG-06"),
    "sig-07-wrong-algorithm": (
        "The manifest.jws is signed with RS256 instead of PS256.",
        "package.zip", {"trustedKeys": TRUSTED}, "TEEF-SIG-07"),
    "sig-07-missing-kid": (
        "The manifest.jws protected header has no kid.",
        "package.zip", {"trustedKeys": TRUSTED}, "TEEF-SIG-07"),
    "sig-08-untrusted-key": (
        "The manifest.jws is signed with a key that is not in the trusted publisher keys.",
        "package.zip", {"trustedKeys": TRUSTED}, "TEEF-SIG-08"),
    "sig-12-manifest-altered": (
        "The manifest.json was changed after it was signed, so the signature does not verify.",
        "package.zip", {"trustedKeys": TRUSTED}, "TEEF-SIG-12"),
    "sig-13-signature-missing": (
        "The recipient requires a signature, but the package has no manifest.jws.",
        "package.zip", {"trustedKeys": TRUSTED, "requireSignature": True}, "TEEF-SIG-13"),
}
assert CASE_META.keys() == SIG_CASES.keys()


def case_json(name: str) -> str:
    description, input_name, context, rule = CASE_META[name]
    case = {"description": description, "input": input_name, "context": context,
            "expected": {"result": "valid" if rule is None else "invalid",
                         "errors": [rule] if rule else [], "warnings": []}}
    return dump_json(case)


def build_cases() -> None:
    for name, make in SIG_CASES.items():
        folder = CASES / name
        folder.mkdir(parents=True, exist_ok=True)
        for rel, data in make().items():
            (folder / rel).write_bytes(data)
        write_text(folder / "case.json", case_json(name))
        print(f"wrote {name}")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--new-keys", action="store_true", help="generate the test keys")
    parser.add_argument("--force", action="store_true", help="overwrite existing key files")
    args = parser.parse_args(argv)
    if args.new_keys:
        new_keys(args.force)
        return 0
    build_cases()
    return 0


if __name__ == "__main__":
    sys.exit(main())
