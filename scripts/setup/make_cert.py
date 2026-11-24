"""Make a self-signed certificate so phones on your Wi-Fi can reach Saathi over https.

Browsers (and the Android app's WebView) only allow the microphone on https pages or on localhost, so
http://192.168.x.x:8000 from a phone has no mic.

    python scripts/setup/make_cert.py              # covers localhost and this PC's current IP addresses
    python scripts/setup/make_cert.py --ip 10.0.0.5

Writes data/certs/saathi.crt and saathi.key, then prints the two .env lines and the certificate's fingerprint.
The Android app shows the same fingerprint the first time it connects; check they match before you trust it.
Make a new certificate if the PC's IP address changes.
"""
import argparse
import datetime
import hashlib
import ipaddress
import socket
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "data" / "certs"


def local_ips() -> set[str]:
    ips = {"127.0.0.1"}
    try:
        ips.update(i[4][0] for i in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET))
    except OSError:
        pass
    try:   # the address used for the default route (no packet is sent)
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("8.8.8.8", 80))
            ips.add(s.getsockname()[0])
    except OSError:
        pass
    return ips


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--ip", action="append", default=[], help="extra IP address to include (repeatable)")
    ap.add_argument("--days", type=int, default=825)
    args = ap.parse_args()

    ips = sorted(local_ips() | set(args.ip))
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Saathi (local)")])
    now = datetime.datetime.now(datetime.timezone.utc)
    alt = [x509.DNSName("localhost"), x509.DNSName(socket.gethostname())] + [x509.IPAddress(ipaddress.ip_address(i)) for i in ips]
    cert = (x509.CertificateBuilder()
            .subject_name(name).issuer_name(name)
            .public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - datetime.timedelta(minutes=5))
            .not_valid_after(now + datetime.timedelta(days=args.days))
            .add_extension(x509.SubjectAlternativeName(alt), critical=False)
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
            .sign(key, hashes.SHA256()))

    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "saathi.key").write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                                       serialization.NoEncryption()))
    (OUT / "saathi.crt").write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    fp = hashlib.sha256(cert.public_bytes(serialization.Encoding.DER)).hexdigest().upper()

    print(f"Wrote {OUT / 'saathi.crt'} and saathi.key for: localhost, {', '.join(ips)}\n")
    print("Add to .env (and set HOST=0.0.0.0 so the phone can reach this PC):")
    print("  SSL_CERTFILE=data/certs/saathi.crt")
    print("  SSL_KEYFILE=data/certs/saathi.key\n")
    print("Fingerprint (the Android app shows the same one):")
    print("  " + ":".join(fp[i:i + 2] for i in range(0, len(fp), 2)))


if __name__ == "__main__":
    main()
