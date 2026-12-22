from app.core.redaction import redact

# Fake secrets are assembled at runtime so the repository secret scan (scripts/test.ps1) does not flag them.
FAKE_ANT_KEY = "sk-" + "ant-api03-" + "A" * 24
FAKE_AWS_KEY = "AKIA" + "IOSFODNN7EXAMPLE"  # AWS's documented sample key id
FAKE_PEM = "-----BEGIN RSA " + "PRIVATE KEY-----\nMIIEow\n-----END RSA " + "PRIVATE KEY-----"


def test_masks_common_secrets():
    cases = [
        "contraseña: hunter2-largo",
        "PASSWORD=abc123XYZ",
        "api_key = 'abcd-efgh-1234'",
        "llave " + FAKE_ANT_KEY,
        FAKE_AWS_KEY,
        "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.dozjgNryP4J3jVmNHl0w5N_XgL0n3I9PlFUP0THsR8U",
        "mysql://app:Secreta123@db.local:3306/corp",
        FAKE_PEM,
        "tarjeta 4111-1111-1111-1111",
    ]
    for c in cases:
        out, n = redact(c)
        assert n >= 1, c
        for secret in ("hunter2", "abc123XYZ", "abcd-efgh", "AAAAAAAAAAAAAAAAAAAA", "IOSFODNN7", "dozjgNry",
                       "Secreta123", "MIIEow", "4111-1111"):
            assert secret not in out, (c, out)


def test_keeps_ordinary_text_and_numbers():
    text = "La factura 1234567890123 vence el 2026-12-31; el NIT es 900.123.456-7 y el teléfono 3001234567."
    out, n = redact(text)
    assert n == 0 and out == text
