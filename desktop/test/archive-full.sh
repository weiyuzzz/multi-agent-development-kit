#!/usr/bin/env bash
# Run from the checkout root, only on a disposable GitHub-hosted Linux runner.
set -euo pipefail
[[ ${RUNNER_ENVIRONMENT:-} == github-hosted && ${RUNNER_OS:-} == Linux ]] || exit 1

if [[ $GITHUB_EVENT_NAME == pull_request ]]; then
    if git diff --quiet --no-renames HEAD^1 HEAD -- .github/workflows/ci.yml \
        desktop/host/{book,recovery,validation}.cjs desktop/test/{archive-full.sh,archive-full.cjs,recovery.test.cjs} \
        desktop/package{,-lock}.json schemas/{desktop-observations,quota-summary}.schema.json; then
        exit 0
    else
        [[ $? == 1 ]]
    fi
fi

npm ci --prefix desktop --ignore-scripts --no-fund --no-audit
# Package only the setup-node runtime and its loader/libraries, without pulling a base image.
runtime=$(mktemp -d "$RUNNER_TEMP/madk-node.XXXXXXXX")
chmod 755 "$runtime"
node=$(command -v node)
cp -L "$node" "$runtime/node"
ldd "$node" | awk '{for (i=1; i<=NF; i++) if ($i ~ /^\//) print $i}' |
    xargs -r cp -L --parents -t "$runtime"
image=$(tar -C "$runtime" -cf - . | docker image import -)
trap 'docker image rm "$image" >/dev/null' EXIT
docker run --rm --network none --read-only --user 65534:65534 \
    --cap-drop ALL --security-opt no-new-privileges \
    --tmpfs /trial:rw,nosuid,nodev,noexec,size=1048576,mode=1777 \
    --mount "type=bind,src=$PWD/desktop,dst=/app/desktop,readonly" \
    --mount "type=bind,src=$PWD/schemas,dst=/app/schemas,readonly" \
    "$image" /node /app/desktop/test/archive-full.cjs
