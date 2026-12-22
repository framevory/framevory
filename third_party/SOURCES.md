# Framevory third-party sources

This archive belongs to one Framevory release. It holds the corresponding source of the GPL
and LGPL components in the release images `ghcr.io/framevory/backend` and
`ghcr.io/framevory/web` of that release.

- `archives/`: the upstream source archives, patches and build scripts of the native
  libraries in the Python packages of the backend image. `manifest.toml` names the address,
  version and license of each archive, and the build recipe of each library: pyav-ffmpeg and
  PyAV for FFmpeg and its codecs, pi-heif for libheif and libde265, rawpy and LibRaw-cmake
  for LibRaw. `SHA256SUMS` lists the SHA-256 sum of each archive.
- `debian-packages-backend.txt` and `debian-packages-web.txt`: the Debian packages of the
  two images, as package, version and source package. Get the source of a Debian package
  with `apt-get source PACKAGE=VERSION` or from https://snapshot.debian.org/.

The Framevory source of the release is the file `framevory-VERSION-source.tar.gz` on the
same release page. The images contain the license notices in `/usr/share/doc/framevory/`.
