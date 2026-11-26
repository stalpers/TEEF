"""Build the signing and encryption (SIG) cases of the TEEF conformance suite.

Run from the repository root:

    python conformance/tools/build_sig_cases.py --new-keys

Requires joserfc (see requirements.txt). --new-keys generates the test keys in
conformance/keys/. The keys are generated once and committed, because cases
built from them depend on the exact key material. The command refuses to
overwrite existing key files unless --force is given.

The private parts of these keys are public. Never use them for real packages.
"""
import argparse
import json
import pathlib
import sys

from joserfc.jwk import RSAKey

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


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--new-keys", action="store_true", help="generate the test keys")
    parser.add_argument("--force", action="store_true", help="overwrite existing key files")
    args = parser.parse_args(argv)
    if args.new_keys:
        new_keys(args.force)
        return 0
    parser.error("nothing to do; pass --new-keys")


if __name__ == "__main__":
    sys.exit(main())
