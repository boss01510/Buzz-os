# Buzz OS Public Keyring Directory

This directory holds **public** Ed25519 TUF root/verification keys and APT
repository public keys only. Private keys and hardware token secrets MUST
never be committed to git; production root/intermediate keys are generated and
held offline under the M-of-N key ceremony documented in `SECURITY.md`.

## Published TUF trust anchor (2026-12-18)

Each file `<keyid>.pub` (hex-encoded Ed25519 public key) pins one TUF key.
The root key signs the root metadata; the other three sign the online roles
(timestamp, snapshot, targets). A bundle built from these anchors verifies
with `Ed25519CatalogVerifier` (`buzz-pkg/buzzd/tuf_ed25519.py`).

- `96502a124da6f17868589b3f58675af8e087bedac335e3916d67bf6ffaec1958.pub` — root key (threshold 1)
- `8921d69b86eaec0691318b3ccae8224e43be313aa7debad9f8c034bee6919fdf.pub` — timestamp key
- `7e0876222eef5875a891f543710c09bdb1ee31ebd0e000e42af4cae821a14ccd.pub` — snapshot key
- `73419f3b858506488567dde2333901e44f84d0dbefbdda5154fa15b953d5f294.pub` — targets key

Private key material for these anchors is stored only under `build/tuf-keys/`
(gitignored).
