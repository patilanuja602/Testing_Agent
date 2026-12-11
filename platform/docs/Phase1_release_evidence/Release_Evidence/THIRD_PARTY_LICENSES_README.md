# Licence texts supplied by this repository for pip-installed dependencies

Some wheels ship no licence file in their `.dist-info`. For those, the licence text was copied **verbatim from the upstream
source repository at the release tag** and recorded here. These files are not part of the dependency; they are evidence for
your compliance file. They do not replace a legal review.

| File | Package | Source (verified at the time of writing) | Bytes | SHA-256 |
|---|---|---|---|---|
| `streamlit-1.65.0-LICENSE.txt` | streamlit 1.65.0 (PyPI metadata: `license_expression = Apache-2.0`) | `https://raw.githubusercontent.com/streamlit/streamlit/1.65.0/LICENSE` (the 1.65.0 wheel on PyPI contains no licence file) | 11,358 | `c95bae1d1ce0235ecccd3560b772ec1efb97f348a79f0fbe0a634f0c2ccefe2c` |
| `streamlit-1.67.0-LICENSE.txt` | streamlit 1.67.0 (PyPI metadata: `license_expression = Apache-2.0`) | `https://raw.githubusercontent.com/streamlit/streamlit/1.67.0/LICENSE` (the 1.67.0 wheel and sdist on PyPI contain no licence file) | 11,358 | `c95bae1d1ce0235ecccd3560b772ec1efb97f348a79f0fbe0a634f0c2ccefe2c` |

Not covered: the third-party JavaScript/CSS that Streamlit's wheel bundles in its pre-built frontend. Their notices are not shipped
in the wheel's `.dist-info` and were not enumerated here: needs legal/security review if your policy requires it.
