# Bundled kdocs-cli runtime

This package bundles the official Linux amd64 build of kdocs-cli 2.9.15 without modification.

- Source: `https://wpsai.wpscdn.cn/skillhub/pro/v2.9.15/releases/kdocs-cli-2.9.15-linux-amd64.tar.gz`
- SHA-256: `cdf0ba150fbfec0b9f8ddb57d7eba0c577eaeb7a9cff8462deaddb4099df93a1`, matching the official `checksums.txt` (kept as `provider/vendor/upstream-checksums.txt`).
- No source code is published upstream, so no patches are applied.

Local fault-injection checks found no client-side retries for write or destructive tools. Platform-level write and destructive retry policy is also `never`.
