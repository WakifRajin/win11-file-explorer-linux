#!/usr/bin/env bash
# Builds a signed APT repository in dist/apt, holding the current version.
#   APT_KEY=<fingerprint> packaging/build-apt-repo.sh             build only
#   APT_KEY=<fingerprint> packaging/build-apt-repo.sh --publish   also replace the gh-pages branch on origin
# Needs dpkg-dev, apt-utils and gpg; no root. Always use the same key: people who already added the
# repository trust only that one. It is AAAB2DEF859F3E9BE0A4DE6C5F728C5A43CFA74D.
set -euo pipefail
umask 022

here="$(cd "$(dirname "$(readlink -f "$0")")/.." && pwd)"
name=win11-file-explorer
: "${APT_KEY:?set it to the fingerprint of the signing key}"
case "${1:-}" in
    ''|--publish) ;;
    *) echo "Unknown option: $1" >&2; exit 2 ;;
esac

"$here/packaging/build-deb.sh"
version="$(sed -n 's/^__version__ = "\(.*\)"$/\1/p' "$here/explorer/__init__.py")"
repo="$here/dist/apt"
rm -rf "${repo:?}"
mkdir -p "$repo/pool/main"
cp "$here/dist/${name}_${version}_all.deb" "$repo/pool/main/"
touch "$repo/.nojekyll"

cd "$repo"
# The package runs on every architecture, but apt looks for the index of its own.
archs="amd64 arm64 armhf i386 ppc64el riscv64 s390x"
for arch in $archs; do
    index="dists/stable/main/binary-$arch"
    mkdir -p "$index"
    dpkg-scanpackages --arch "$arch" pool > "$index/Packages"
    gzip -9nk "$index/Packages"
done
release="$(apt-ftparchive \
    -o APT::FTPArchive::Release::Origin="$name" \
    -o APT::FTPArchive::Release::Label="$name" \
    -o APT::FTPArchive::Release::Suite=stable \
    -o APT::FTPArchive::Release::Codename=stable \
    -o APT::FTPArchive::Release::Components=main \
    -o APT::FTPArchive::Release::Architectures="$archs" \
    release dists/stable)"
printf '%s\n' "$release" > dists/stable/Release
gpg --yes --local-user "$APT_KEY" --clearsign -o dists/stable/InRelease dists/stable/Release
gpg --yes --local-user "$APT_KEY" --armor --detach-sign -o dists/stable/Release.gpg dists/stable/Release
gpg --yes --export "$APT_KEY" > "$name.gpg"
echo "Built $repo"

if [ "${1:-}" = --publish ]; then
    # The branch holds only generated files, so it is replaced each time and keeps no history.
    cd "$here"
    export GIT_INDEX_FILE="$here/dist/apt.index"
    rm -f "$GIT_INDEX_FILE"
    git --work-tree="$repo" add --all --force .
    commit="$(git commit-tree "$(git write-tree)" -m "Publish $version")"
    rm -f "$GIT_INDEX_FILE"
    git push --force origin "$commit:refs/heads/gh-pages"
fi
