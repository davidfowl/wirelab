"""Make the certificates that cases.py names, with the `openssl` program.

    python3 conformance/tls/certificates.py FOLDER

Every run makes new keys, and none is ever stored in Git. The names end in .test, which
nobody can own (RFC 6761)."""
from pathlib import Path
import subprocess
import sys
import time

DAY = 86400
# name: (issuer, days from now that it begins and ends, key, extensions)
SERVER = "extendedKeyUsage=serverAuth"
NAME = "subjectAltName=DNS:origin.test"
AUTHORITY = "basicConstraints=critical,CA:TRUE\nkeyUsage=critical,keyCertSign,cRLSign"
CERTIFICATES = {
    "root": (None, -30, 300, "ec", AUTHORITY),
    "stranger": (None, -30, 300, "ec", AUTHORITY),
    "middle": ("root", -30, 200, "ec", AUTHORITY),
    "only_example": ("root", -30, 200, "ec", AUTHORITY + "\nnameConstraints=critical,permitted;DNS:example.test"),
    "good": ("root", -1, 30, "ec", f"{NAME}\n{SERVER}"),
    "good_rsa": ("root", -1, 30, "rsa:2048", f"{NAME}\n{SERVER}"),
    "below_middle": ("middle", -1, 30, "ec", f"{NAME}\n{SERVER}"),
    "wildcard": ("root", -1, 30, "ec", f"subjectAltName=DNS:*.origin.test\n{SERVER}"),
    "address": ("root", -1, 30, "ec", f"subjectAltName=IP:127.0.0.1\n{SERVER}"),
    "address_as_name": ("root", -1, 30, "ec", f"subjectAltName=DNS:127.0.0.1\n{SERVER}"),
    "other_name": ("root", -1, 30, "ec", f"subjectAltName=DNS:other.test\n{SERVER}"),
    # The subject of each certificate says origin.test. Only this one has nothing else.
    "subject_only": ("root", -1, 30, "ec", SERVER),
    "expired": ("root", -20, -10, "ec", f"{NAME}\n{SERVER}"),
    "not_yet": ("root", 10, 20, "ec", f"{NAME}\n{SERVER}"),
    "for_clients": ("root", -1, 30, "ec", f"{NAME}\nextendedKeyUsage=clientAuth"),
    "weak_key": ("root", -1, 30, "rsa:1024", f"{NAME}\n{SERVER}"),
    "by_a_stranger": ("stranger", -1, 30, "ec", f"{NAME}\n{SERVER}"),
    "own_issuer": (None, -1, 30, "ec", f"{NAME}\n{SERVER}\nbasicConstraints=critical,CA:FALSE"),
    # Signed by a certificate that may not sign others.
    "below_a_leaf": ("good", -1, 30, "ec", f"{NAME}\n{SERVER}"),
    "outside_constraint": ("only_example", -1, 30, "ec", f"{NAME}\n{SERVER}"),
}


def make(folder, certificates=CERTIFICATES):
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)

    def run(*args):
        done = subprocess.run(["openssl", *map(str, args)], cwd=folder, capture_output=True, text=True)
        if done.returncode:
            raise SystemExit(f"openssl {args[0]}: {done.stderr}")

    def at(days):
        return time.strftime("%y%m%d%H%M%SZ", time.gmtime(time.time() + days * DAY))

    for name, (issuer, begins, ends, key, extensions) in certificates.items():
        if key == "ec":
            run("genpkey", "-algorithm", "EC", "-pkeyopt", "ec_paramgen_curve:P-256", "-out", f"{name}.key")
        else:
            run("genpkey", "-algorithm", "RSA", "-pkeyopt", f"rsa_keygen_bits:{key.split(':')[1]}", "-out", f"{name}.key")
        authority = extensions.startswith(AUTHORITY)
        subject = f"/CN={name}" if authority else "/CN=origin.test"
        run("req", "-new", "-key", f"{name}.key", "-subj", subject, "-out", f"{name}.csr")
        (folder / f"{name}.index").write_text("")
        # `openssl ca` is the one command of OpenSSL 3.0 that takes both dates.
        (folder / f"{name}.cnf").write_text(
            f"[ca]\ndefault_ca=it\n[it]\ndatabase={name}.index\nnew_certs_dir=.\nrand_serial=yes\ndefault_md=sha256\n"
            f"policy=any\nunique_subject=no\nx509_extensions=ext\n[any]\ncommonName=supplied\n"
            f"[ext]\nsubjectKeyIdentifier=hash\n{'' if issuer is None else 'authorityKeyIdentifier=keyid'}\n{extensions}\n")
        signer = ("-selfsign", "-keyfile", f"{name}.key") if issuer is None else ("-cert", f"{issuer}.pem", "-keyfile", f"{issuer}.key")
        run("ca", "-batch", "-config", f"{name}.cnf", "-in", f"{name}.csr", *signer,
            "-startdate", at(begins), "-enddate", at(ends), "-notext", "-out", f"{name}.pem")
    return folder


if __name__ == "__main__":
    make(sys.argv[1])
