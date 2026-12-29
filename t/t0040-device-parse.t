#!/bin/sh

test_description='Check that all shipped device scripts parse'

. `dirname $0`/sharness.sh

powermand=$SHARNESS_BUILD_DIRECTORY/src/powerman/powermand
devicesdir=$SHARNESS_TEST_SRCDIR/../etc/devices
simdir=$SHARNESS_BUILD_DIRECTORY/t/simulators
vpcd=$simdir/vpcd
vpcdev=$SHARNESS_TEST_SRCDIR/etc/vpc.dev

# Most device scripts are not exercised by any other test.  Load each
# one into a minimal but complete config, which also has a vpc device
# with one node, and check that powermand accepts it.  With --stdio and
# no input, powermand exits as soon as it has started.

# make_conf devfile
make_conf() {
	cat <<-EOT
	include "$vpcdev"
	include "$1"
	device "d0" "vpc" "$vpcd |&"
	node "t0" "d0" "0"
	EOT
}

test_expect_success 'a script with a syntax error is rejected' '
	echo syntaxerror >bad.dev &&
	make_conf $(pwd)/bad.dev >bad.conf &&
	test_must_fail $powermand --stdio -c bad.conf </dev/null 2>bad.err &&
	grep "parse error: .*bad.dev::1" bad.err
'

for dev in $devicesdir/*.dev; do
	name=$(basename $dev)
	test_expect_success "$name parses" "
		make_conf $dev >$name.conf &&
		$powermand --stdio -c $name.conf </dev/null >/dev/null
	"
done

test_done

# vi: set ft=sh
