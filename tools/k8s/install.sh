# Install a pinned kubectl if the sandbox image has none.
KUBECTL_VERSION="${ABS_AGENT_KUBECTL_VERSION:-v1.34.1}"
if ! command -v kubectl >/dev/null 2>&1; then
  arch=$(uname -m); case "$arch" in x86_64) arch=amd64;; aarch64|arm64) arch=arm64;; esac
  curl -fsSLo /usr/local/bin/kubectl "https://dl.k8s.io/release/${KUBECTL_VERSION}/bin/linux/${arch}/kubectl" \
    && chmod +x /usr/local/bin/kubectl \
    || echo "WARNING: could not install kubectl; k8s_* tools will fail."
fi
