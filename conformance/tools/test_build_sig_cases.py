"""Tests for build_sig_cases.py. Run: python conformance/tools/test_build_sig_cases.py"""
import json
import pathlib
import sys
import unittest

import jsonschema
from joserfc.jwk import RSAKey

TOOLS = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(TOOLS))

CONFORMANCE = TOOLS.parent
KEYS = CONFORMANCE / "keys"
CASES = CONFORMANCE / "0.1.0"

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


if __name__ == "__main__":
    unittest.main()
