#!/bin/sh
# Builds every library of the lab into inst/<name>.  Runs outside the source trees.
set -e
L=$(cd "$(dirname "$0")" && pwd); S=$L/src; I=$L/inst; B=$L/build
for v in 35 41; do
  mkdir -p $B/ossl$v; cd $B/ossl$v
  $S/ossl$v/config --prefix=$I/ossl$v --libdir=lib no-docs no-tests no-apps >cfg.log 2>&1 || $S/ossl$v/config --prefix=$I/ossl$v --libdir=lib no-docs no-tests >cfg.log 2>&1
  make -j4 >make.log 2>&1; make install_sw >inst.log 2>&1; echo ossl$v ok
done
cmake -S $S/aws-lc -B $B/awslc -GNinja -DCMAKE_BUILD_TYPE=Release -DBUILD_TESTING=OFF -DBUILD_SHARED_LIBS=OFF -DCMAKE_INSTALL_PREFIX=$I/awslc -DCMAKE_INSTALL_LIBDIR=lib >$B/awslc.log 2>&1
ninja -C $B/awslc install >>$B/awslc.log 2>&1; echo awslc ok
cmake -S $S/nghttp3 -B $B/nghttp3 -GNinja -DCMAKE_BUILD_TYPE=Release -DENABLE_LIB_ONLY=ON -DENABLE_STATIC_LIB=ON -DENABLE_SHARED_LIB=OFF -DCMAKE_POSITION_INDEPENDENT_CODE=ON -DCMAKE_INSTALL_PREFIX=$I/nghttp3 -DCMAKE_INSTALL_LIBDIR=lib >$B/nghttp3.log 2>&1
ninja -C $B/nghttp3 install >>$B/nghttp3.log 2>&1; echo nghttp3 ok
for t in ossl35 ossl41 awslc; do
  if [ $t = awslc ]; then X="-DENABLE_BORINGSSL=ON -DENABLE_OPENSSL=OFF -DBORINGSSL_INCLUDE_DIR=$I/awslc/include -DBORINGSSL_LIBRARIES=$I/awslc/lib/libssl.a;$I/awslc/lib/libcrypto.a;-lstdc++;-lpthread"; else X="-DENABLE_OPENSSL=ON -DOPENSSL_ROOT_DIR=$I/$t"; fi
  # shellcheck disable=SC2046 # the options are separate words
  cmake -S $S/ngtcp2 -B $B/ngtcp2-$t -GNinja -DCMAKE_BUILD_TYPE=Release -DENABLE_LIB_ONLY=ON -DENABLE_STATIC_LIB=ON -DENABLE_SHARED_LIB=OFF -DCMAKE_POSITION_INDEPENDENT_CODE=ON -DCMAKE_INSTALL_PREFIX=$I/ngtcp2-$t -DCMAKE_INSTALL_LIBDIR=lib "$(echo "$X" | cut -d' ' -f1)" $(echo "$X" | cut -s -d' ' -f2-) >$B/ngtcp2-$t.log 2>&1
  ninja -C $B/ngtcp2-$t install >>$B/ngtcp2-$t.log 2>&1; echo ngtcp2-$t ok
done
