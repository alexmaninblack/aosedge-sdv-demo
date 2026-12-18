# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
FROM ghcr.io/paperclipai/paperclip@sha256:ab6ee18e02ff5ea985339753dff3c1d5aec0318f1024be8e450d6f5ea71c0c57 AS runtime
USER root
RUN install -d -o node -g node /opt/engineering /opt/engineering/aidlc /opt/engineering/bin /tmp/release
COPY --from=releases --chown=node:node aidlc-linux-arm64 aidlc-runtime-2.11.5.tar.gz version.json checksums.txt aidlc-release.intoto.jsonl codex-aarch64-unknown-linux-musl.tar.gz /tmp/release/
RUN cd /tmp/release && sha256sum -c <<'CHECKSUMS'
b8d3e5d0b0b2900bdac3a62309a35ba16771e456c87aeabb984206414bcc5c3a  aidlc-linux-arm64
5812f60f263b6b41d555bc57040c33c803100476a8378075bcd1568b48f69bed  aidlc-runtime-2.11.5.tar.gz
34de96c8d502732c305e55b28418b4a4b645c23544f1eebce6e6cb5ac6ab24a5  version.json
d5207d86e9e06acfcb46e4e542437f74d279b057e4cc60a2d27f8e70ce68ba64  checksums.txt
1e59df0184f113a1a3410dd5ce0b369b99a1adfef33f39bd09bd725abbb3bb00  aidlc-release.intoto.jsonl
0e9d1672dababe7ff0acdb78126d44faefaba7481805e7f1adad6f96e371275f  codex-aarch64-unknown-linux-musl.tar.gz
CHECKSUMS
RUN chmod 755 /tmp/release/aidlc-linux-arm64 && tar -xOzf /tmp/release/codex-aarch64-unknown-linux-musl.tar.gz > /opt/engineering/bin/codex && chmod 755 /opt/engineering/bin/codex
ENV AIDLC_INSTALL_ROOT=/opt/engineering/aidlc AIDLC_BIN_DIR=/opt/engineering/bin
ENV PATH="/opt/engineering/bin:${PATH}"
USER node
RUN /tmp/release/aidlc-linux-arm64 system lifecycle install-apply --from /tmp/release --version 2.11.5
FROM ghcr.io/paperclipai/paperclip@sha256:ab6ee18e02ff5ea985339753dff3c1d5aec0318f1024be8e450d6f5ea71c0c57
COPY --from=runtime --chown=node:node /opt/engineering/aidlc /opt/engineering/aidlc
COPY --from=runtime --chown=node:node /opt/engineering/bin /opt/engineering/bin
ENV AIDLC_INSTALL_ROOT=/opt/engineering/aidlc AIDLC_BIN_DIR=/opt/engineering/bin
ENV PATH="/opt/engineering/bin:${PATH}"
USER node
WORKDIR /work
ENTRYPOINT []
CMD ["aidlc", "--version"]
