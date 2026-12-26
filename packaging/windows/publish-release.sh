#!/usr/bin/env bash
# Publish only the validated installer from this exact main revision.
set -euo pipefail
fail() { printf '%s\n' "$*" >&2; exit 1; }
[[ "$REPO" == Memorithm/repotopo && "$SHA" =~ ^[0-9a-f]{40}$ ]] || fail 'Wrong release repository or commit'
[[ "$VERSION" =~ ^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$ ]] || fail 'Invalid version'
test "$(git rev-parse HEAD)" = "$SHA" || fail 'Wrong source checkout'
test "$(python3 -c 'from repotopo import __version__; print(__version__)')" = "$VERSION" || fail 'Build/source version mismatch'
tag="v$VERSION"
assert_main() {
    test "$(gh api "repos/$REPO/git/ref/heads/main" --jq .object.sha)" = "$SHA" || fail 'Main advanced; release the current revision instead'
}
tag_commit() {
    local refs
    refs=$(git ls-remote "https://github.com/$REPO.git" "refs/tags/$tag" "refs/tags/$tag^{}") || return 1
    printf '%s\n' "$refs" | awk '/\^\{\}$/ { peeled=$1 } $2 !~ /\^\{\}$/ { direct=$1 } END { print (peeled ? peeled : direct) }'
}
validate_release() {
    local json
    json=$(gh api "repos/$REPO/releases/tags/$tag")
    jq -e --arg tag "$tag" '
        .tag_name == $tag and (.draft | not) and (.prerelease | not)
        and ([.assets[] | select(.state == "uploaded" and .size > 0) | .name] | sort)
            == ["RepoTopo-Setup.exe", "RepoTopo-Setup.exe.sha256"]
        and all(.assets[]; .digest | type == "string" and test("^sha256:[0-9a-f]{64}$"))
    ' <<<"$json" >/dev/null
}
test -s dist/RepoTopo-Setup.exe && test -s dist/RepoTopo-Setup.exe.sha256 || fail 'Installer files missing'
# PowerShell writes CRLF; enforce the exact single expected checksum record.
checksum=$(tr -d '\r' <dist/RepoTopo-Setup.exe.sha256)
[[ "$checksum" =~ ^[0-9a-f]{64}\ \ RepoTopo-Setup\.exe$ ]] || fail 'Invalid checksum manifest'
(cd dist && printf '%s\n' "$checksum" | sha256sum --strict -c -)
if [[ "${1:-}" == --check-only ]]; then
    printf 'REPOTOPO_PACKAGE_VERIFIED %s %s\n' "$tag" "$SHA"
    exit 0
fi
[[ $# == 0 ]] || fail 'Unknown publication mode'
assert_main
latest=$(gh api "repos/$REPO/releases/latest" --jq .tag_name)
[[ "$latest" =~ ^v[0-9]+\.[0-9]+\.[0-9]+$ ]] || fail 'Unexpected existing latest release'
target=$(tag_commit)
if [[ -n "$target" ]]; then
    # Never re-point tags or overwrite a published installer.
    test "$target" = "$SHA" || fail "Version $VERSION already belongs to another commit; increment __version__"
    validate_release || fail 'Existing release is incomplete; inspect it manually'
    test "$latest" = "$tag" || fail 'Existing release is not Latest'
    printf 'Already published and verified: %s\n' "$tag"
    exit 0
fi
test "$latest" != "$tag" || fail 'Latest release lacks its tag'
test "$(printf '%s\n' "$latest" "$tag" | sort -V | tail -1)" = "$tag" || fail 'Refusing to replace Latest with an older version'
assert_main
gh release create "$tag" dist/RepoTopo-Setup.exe dist/RepoTopo-Setup.exe.sha256 \
    --repo "$REPO" --target "$SHA" --title "RepoTopo $VERSION" --latest \
    --notes "Windows installer (Python and Git included, no administrator rights). Built from commit $SHA, tested by silent install and local analysis. Download RepoTopo-Setup.exe; verify its SHA-256 with the accompanying file."
test "$(tag_commit)" = "$SHA" || fail 'Published tag does not match the tested commit'
validate_release || fail 'Published release assets are incomplete'
for file in RepoTopo-Setup.exe RepoTopo-Setup.exe.sha256; do
    digest=$(sha256sum "dist/$file" | cut -d' ' -f1)
    actual=$(gh api "repos/$REPO/releases/tags/$tag" --jq ".assets[] | select(.name == \"$file\") | .digest")
    test "$actual" = "sha256:$digest" || fail "Published asset digest mismatch: $file"
done
test "$(gh api "repos/$REPO/releases/latest" --jq .tag_name)" = "$tag" || fail 'Latest does not point to this release'
printf 'REPOTOPO_RELEASE_VERIFIED %s %s\n' "$tag" "$SHA"
