"""Tests for build_sig_cases.py. Run: python conformance/tools/test_build_sig_cases.py"""
import io
import json
import pathlib
import sys
import unittest
import zipfile

import jsonschema
from joserfc import jwe, jws
from joserfc.jwk import KeySet, RSAKey

TOOLS = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(TOOLS))

CONFORMANCE = TOOLS.parent
KEYS = CONFORMANCE / "keys"
CASES = CONFORMANCE / "0.1.0"

import build_sig_cases  # noqa: E402

SCHEMA_FILE = CONFORMANCE.parent / "docs" / "schema" / "tprm-evidence-exchange-0.1.0.schema.json"
JWE_HEADER = {"alg": "RSA-OAEP-256", "enc": "A256GCM", "cty": "application/zip",
              "kid": "example-recipient-enc-1"}

PEMS = ["publisher-signing", "other-signing", "recipient-encryption", "other-recipient"]


def load_pem(name):
    return RSAKey.import_key((KEYS / f"{name}.pem").read_bytes())


class KeysTest(unittest.TestCase):
    def test_keys_exist_and_match(self):
        for name in PEMS:
            key = load_pem(name)
            self.assertTrue(key.is_private, name)
            self.assertEqual(key.public_key.key_size, 3072, name)
        jwks = json.loads((KEYS / "trusted-publishers.jwks").read_text(encoding="utf-8"))
        self.assertEqual(len(jwks["keys"]), 1)
        pub = RSAKey.import_key(jwks["keys"][0])
        self.assertEqual(pub.thumbprint(), load_pem("publisher-signing").thumbprint())
        self.assertEqual(jwks["keys"][0]["use"], "sig")
        self.assertEqual(jwks["keys"][0]["kid"], "example-publisher-sign-1")
        enc = json.loads((KEYS / "recipient-encryption.jwk").read_text(encoding="utf-8"))
        self.assertEqual(
            RSAKey.import_key(enc).thumbprint(), load_pem("recipient-encryption").thumbprint()
        )
        self.assertEqual(enc["use"], "enc")
        self.assertEqual(enc["kid"], "example-recipient-enc-1")
        for field in ("d", "p", "q", "dp", "dq", "qi"):
            self.assertNotIn(field, enc)
            self.assertNotIn(field, jwks["keys"][0])


class CaseSchemaTest(unittest.TestCase):
    def test_all_case_json_valid(self):
        schema = json.loads((CONFORMANCE / "case.schema.json").read_text(encoding="utf-8"))
        validator = jsonschema.Draft202012Validator(
            schema, format_checker=jsonschema.Draft202012Validator.FORMAT_CHECKER
        )
        paths = sorted(CASES.glob("*/case.json"))
        self.assertTrue(paths)
        for path in paths:
            case = json.loads(path.read_text(encoding="utf-8"))
            errors = list(validator.iter_errors(case))
            self.assertEqual(errors, [], str(path))

    def test_key_context_fields(self):
        schema = json.loads((CONFORMANCE / "case.schema.json").read_text(encoding="utf-8"))
        validator = jsonschema.Draft202012Validator(schema)
        base = {
            "description": "x",
            "input": "package.jwe",
            "expected": {"result": "valid", "errors": [], "warnings": []},
        }
        ok = dict(base, context={"trustedKeys": "../../keys/t.jwks", "requireSignature": True,
                                 "decryptionKey": "k.pem", "decryptionKeyId": "kid"})
        self.assertTrue(validator.is_valid(ok))
        bad = dict(base, context={"decryptionKey": "k.pem"})
        self.assertFalse(validator.is_valid(bad))


def case_dir(name):
    return CASES / name


def read_jwe(name):
    return (case_dir(name) / "package.jwe").read_text(encoding="ascii")


def decrypt(name, key_name="recipient-encryption"):
    return jwe.decrypt_compact(
        read_jwe(name), load_pem(key_name), algorithms=["RSA-OAEP-256", "RSA-OAEP", "A256GCM", "A128GCM"]
    )


def zip_from(data):
    return zipfile.ZipFile(io.BytesIO(data))


def jws_input(name):
    """Return the compact JWS text and the manifest bytes of a case."""
    d = case_dir(name)
    if (d / "package.zip").exists():
        with zip_from((d / "package.zip").read_bytes()) as z:
            return z.read("manifest.jws").decode("ascii"), z.read("manifest.json")
    raise AssertionError(name)


class SigCasesTest(unittest.TestCase):
    def test_sig_cases_built(self):
        self.assertEqual(len(build_sig_cases.SIG_CASES), 14)
        for name, files in build_sig_cases.SIG_CASES.items():
            self.assertTrue((case_dir(name) / "case.json").is_file(), name)
            self.assertTrue(callable(files), name)
            case = json.loads((case_dir(name) / "case.json").read_text(encoding="utf-8"))
            self.assertTrue((case_dir(name) / case["input"]).is_file(), name)

    def test_valid_signed_verifies(self):
        compact, manifest = jws_input("valid-signed-package")
        with zip_from((case_dir("valid-signed-package") / "package.zip").read_bytes()) as z:
            self.assertEqual(sorted(z.namelist()), ["manifest.json", "manifest.jws"])
        jwks = json.loads((KEYS / "trusted-publishers.jwks").read_text(encoding="utf-8"))
        obj = jws.deserialize_compact(
            compact, KeySet.import_key_set(jwks), payload=manifest, algorithms=["PS256"]
        )
        self.assertEqual(obj.headers(), {"alg": "PS256", "kid": "example-publisher-sign-1"})

    def test_valid_encrypted_decrypts(self):
        obj = decrypt("valid-encrypted-package")
        self.assertEqual(obj.headers(), JWE_HEADER)
        self.assertTrue(obj.plaintext.startswith(b"PK"))

    def test_negative_cases_have_their_defect(self):
        self.assertEqual(decrypt("sig-03-wrong-enc").headers()["enc"], "A128GCM")
        self.assertNotIn("cty", decrypt("sig-03-missing-cty").headers())
        compact, _ = jws_input("sig-07-wrong-algorithm")
        self.assertEqual(jws.extract_compact(compact.encode("ascii")).headers()["alg"], "RS256")
        compact, _ = jws_input("sig-07-missing-kid")
        self.assertNotIn("kid", jws.extract_compact(compact.encode("ascii")).headers())
        compact, _ = jws_input("sig-06-attached-payload")
        self.assertTrue(compact.split(".")[1])
        with self.assertRaises(Exception):
            decrypt("sig-04-wrong-recipient")
        with self.assertRaises(Exception):
            decrypt("sig-04-tampered-ciphertext")
        compact, _ = jws_input("sig-08-untrusted-key")
        self.assertEqual(
            jws.extract_compact(compact.encode("ascii")).headers()["kid"], "example-other-sign-1"
        )

    def test_encrypted_signed_and_inner_cases(self):
        with zip_from(decrypt("valid-encrypted-signed-package").plaintext) as z:
            self.assertEqual(sorted(z.namelist()), ["manifest.json", "manifest.jws"])
        with zip_from(decrypt("sig-05-invalid-inner-package").plaintext) as z:
            manifest = json.loads(z.read("manifest.json"))
            item = manifest["evidence"][-1]["content"]
            self.assertEqual(item["mode"], "file")
            import hashlib
            self.assertNotEqual(hashlib.sha256(z.read(item["path"])).hexdigest(), item["sha256"])
        with zip_from((case_dir("sig-13-signature-missing") / "package.zip").read_bytes()) as z:
            self.assertEqual(z.namelist(), ["manifest.json"])

    def test_manifest_altered_after_signing(self):
        compact, manifest = jws_input("sig-12-manifest-altered")
        key = load_pem("publisher-signing")
        with self.assertRaises(Exception):
            jws.deserialize_compact(compact, key, payload=manifest, algorithms=["PS256"])

    def test_manifests_schema_valid(self):
        schema = json.loads(SCHEMA_FILE.read_text(encoding="utf-8"))
        validator = jsonschema.Draft202012Validator(
            schema, format_checker=jsonschema.Draft202012Validator.FORMAT_CHECKER
        )
        for name in build_sig_cases.SIG_CASES:
            d = case_dir(name)
            if (d / "package.zip").exists():
                data = (d / "package.zip").read_bytes()
            else:
                data = decrypt(name).plaintext if name != "sig-04-wrong-recipient" and                     name != "sig-04-tampered-ciphertext" else None
            if data is None:
                continue  # cannot be decrypted by design; built from the same manifest
            with zip_from(data) as z:
                manifest = json.loads(z.read("manifest.json"))
            self.assertEqual(list(validator.iter_errors(manifest)), [], name)

    def test_case_json_matches_design(self):
        expected = {
            "sig-03-wrong-enc": "TEEF-SIG-03", "sig-03-missing-cty": "TEEF-SIG-03",
            "sig-04-wrong-recipient": "TEEF-SIG-04", "sig-04-tampered-ciphertext": "TEEF-SIG-04",
            "sig-05-invalid-inner-package": "TEEF-EV-11", "sig-06-attached-payload": "TEEF-SIG-06",
            "sig-07-wrong-algorithm": "TEEF-SIG-07", "sig-07-missing-kid": "TEEF-SIG-07",
            "sig-08-untrusted-key": "TEEF-SIG-08", "sig-12-manifest-altered": "TEEF-SIG-12",
            "sig-13-signature-missing": "TEEF-SIG-13",
        }
        for name, rule in expected.items():
            case = json.loads((case_dir(name) / "case.json").read_text(encoding="utf-8"))
            self.assertEqual(case["expected"],
                             {"result": "invalid", "errors": [rule], "warnings": []}, name)
        for name in ("valid-signed-package", "valid-encrypted-package",
                     "valid-encrypted-signed-package"):
            case = json.loads((case_dir(name) / "case.json").read_text(encoding="utf-8"))
            self.assertEqual(case["expected"], {"result": "valid", "errors": [], "warnings": []})


if __name__ == "__main__":
    unittest.main()
