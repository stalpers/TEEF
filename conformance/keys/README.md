Test keys for the conformance suite. Their private parts are public. Never use them for real packages.

| File | Key ID | Use |
|---|---|---|
| `publisher-signing.pem` | `example-publisher-sign-1` | Signs packages. Its public key is in `trusted-publishers.jwks`. |
| `other-signing.pem` | `example-other-sign-1` | Signs packages as a publisher the recipient does not trust. |
| `recipient-encryption.pem` | `example-recipient-enc-1` | Recipient key that decrypts packages. Its public key is `recipient-encryption.jwk`. |
| `other-recipient.pem` | `example-other-recipient-1` | A different recipient key, for packages the recipient cannot decrypt. |

All private keys are unencrypted PKCS#8 PEM, RSA-3072. The keys are generated once and committed, so cases built from them stay stable. `python conformance/tools/build_sig_cases.py --new-keys` refuses to overwrite them unless `--force` is given.
