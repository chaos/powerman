#!/bin/bash
#
# Install the packages needed to build powerman and its Debian
# package with "make deb".  Extra arguments are passed to apt-get,
# e.g. -y.
#

apt-get install --no-install-recommends "$@" \
  autoconf \
  automake \
  libtool \
  build-essential \
  pkg-config \
  git \
  ca-certificates \
  bison \
  flex \
  debhelper \
  devscripts \
  dpkg-dev \
  libsnmp-dev \
  libwrap0-dev \
  libcurl4-gnutls-dev \
  libgenders-dev \
  libjansson-dev
