#!/usr/bin/env bash
# Builds a signed APT repository in dist/apt: what is published now, with the current version of this app.
#   APT_KEY=<fingerprint> packaging/build-apt-repo.sh                        build only
#   APT_KEY=<fingerprint> packaging/build-apt-repo.sh --publish              also replace the gh-pages branch on origin
#   APT_KEY=<fingerprint> packaging/build-apt-repo.sh [--publish] FILE.deb   put in this package instead of this app
# The repository also holds win11-desktop, from https://github.com/WakifRajin/win11-desktop-linux. Of each package
# it keeps the newest version; the packages that are not given stay as they are.
# Needs dpkg-dev, apt-utils and gpg; no root. Always use the same key: people who already added the
# repository trust only that one. It is AAAB2DEF859F3E9BE0A4DE6C5F728C5A43CFA74D.
set -euo pipefail
umask 022

here="$(cd "$(dirname "$(readlink -f "$0")")/.." && pwd)"
name=win11-file-explorer
: "${APT_KEY:?set it to the fingerprint of the signing key}"
publish=
[ "${1:-}" != --publish ] || { publish=1; shift; }
debs=()
for file in "$@"; do
    [ -f "$file" ] && [ "${file##*.}" = deb ] || { echo "Not a package: $file" >&2; exit 2; }
    debs+=("$(readlink -f "$file")")
done

if [ ${#debs[@]} -eq 0 ]; then
    "$here/packaging/build-deb.sh"
    version="$(sed -n 's/^__version__ = "\(.*\)"$/\1/p' "$here/explorer/__init__.py")"
    debs=("$here/dist/${name}_${version}_all.deb")
fi
repo="$here/dist/apt"
rm -rf "${repo:?}"
mkdir -p "$repo/pool/main"
git -C "$here" fetch --quiet origin +refs/heads/gh-pages:refs/remotes/origin/gh-pages
published="$(git -C "$here" rev-parse refs/remotes/origin/gh-pages)"
git -C "$here" archive "$published" pool | tar -x -C "$repo"
what=
for deb in "${debs[@]}"; do
    package="$(dpkg-deb -f "$deb" Package)" new="$(dpkg-deb -f "$deb" Version)"
    for old in "$repo/pool/main/${package}"_*.deb; do
        [ -e "$old" ] || continue
        have="$(dpkg-deb -f "$old" Version)"
        if dpkg --compare-versions "$new" lt "$have"; then
            echo "$package $have is published already, and $new is older." >&2; exit 1
        fi
        # apt refuses a file that changed while its version did not.
        if [ "$new" = "$have" ] && ! cmp -s "$deb" "$old"; then
            echo "Another $package $new is published already. Give the new one a higher version." >&2; exit 1
        fi
        rm "$old"
    done
    install -m 644 "$deb" "$repo/pool/main/"
    what="$what${what:+, }$package $new"
done
touch "$repo/.nojekyll"

cd "$repo"
# The packages run on every architecture, but apt looks for the index of its own.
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

if [ "$publish" ]; then
    # The branch holds only generated files, so it is replaced each time and keeps no history.
    cd "$here"
    export GIT_INDEX_FILE="$here/dist/apt.index"
    rm -f "$GIT_INDEX_FILE"
    git --work-tree="$repo" add --all --force .
    commit="$(git commit-tree "$(git write-tree)" -m "Publish $what")"
    rm -f "$GIT_INDEX_FILE"
    git push --force-with-lease="gh-pages:$published" origin "$commit:refs/heads/gh-pages"
fi
