#!/bin/sh

test_description='Check APC AOS v6 device script'

. `dirname $0`/sharness.sh

if ! test_have_prereq PYSIM; then
	skip_all='python >= 3.6 is needed for device simulators'
	test_done
fi

powermand=$SHARNESS_BUILD_DIRECTORY/src/powerman/powermand
powerman=$SHARNESS_BUILD_DIRECTORY/src/powerman/powerman
apcdev=$SHARNESS_TEST_SRCDIR/../etc/devices/apc-aos6-24.dev

# Use port = 11000 + test number
# That way there won't be port conflicts with make -j
testaddr=localhost:11042

makeoutput() {
	printf "on:      %s\n" $1
	printf "off:     %s\n" $2
	printf "unknown: %s\n" $3
}

# p1 has named outlets, which appear in olStatus output.
test_expect_success 'create powerman.conf with two 24 outlet PDUs' '
	cat >powerman.conf <<-EOT
	listen "$testaddr"
	include "$apcdev"
	device "p0" "apc-aos6-24" "$pmsim apc-aos6 |&"
	device "p1" "apc-aos6-24" "$pmsim apc-aos6 --outlet-name=Server |&"
	node "t[0-23]" "p0" "[1-24]"
	node "t[24-47]" "p1" "[1-24]"
	EOT
'
test_expect_success 'start powerman daemon and wait for it to start' '
	$powermand -Y -c powerman.conf &
	echo $! >powermand.pid &&
	$powerman --retry-connect=100 --server-host=$testaddr -d
'
test_expect_success 'powerman -q shows all off' '
	$powerman -h $testaddr -q >query.out &&
	makeoutput "" "t[0-47]" "" >query.exp &&
	test_cmp query.exp query.out
'
test_expect_success 'powerman -1 t0,t24 works' '
	$powerman -h $testaddr -1 t0,t24 >on.out &&
	echo Command completed successfully >on.exp &&
	test_cmp on.exp on.out
'
test_expect_success 'powerman -q shows t0,t24 on' '
	$powerman -h $testaddr -q >query2.out &&
	makeoutput "t[0,24]" "t[1-23,25-47]" "" >query2.exp &&
	test_cmp query2.exp query2.out
'
test_expect_success 'powerman -q t24 uses the status script' '
	$powerman -h $testaddr -T -q t24 >query3.out &&
	grep -F "send(p1): '"'"'olStatus 1" query3.out &&
	grep "^on: *t24$" query3.out
'
test_expect_success 'powerman -c t0 works' '
	$powerman -h $testaddr -c t0 >cycle.out &&
	echo Command completed successfully >cycle.exp &&
	test_cmp cycle.exp cycle.out
'
test_expect_success 'powerman -0 t0,t24 works' '
	$powerman -h $testaddr -0 t0,t24 >off.out &&
	echo Command completed successfully >off.exp &&
	test_cmp off.exp off.out
'
test_expect_success 'powerman -q shows all off' '
	$powerman -h $testaddr -q >query4.out &&
	makeoutput "" "t[0-47]" "" >query4.exp &&
	test_cmp query4.exp query4.out
'
test_expect_success 'powerman -1 t[0-47] uses olOn all' '
	$powerman -h $testaddr -T -1 t[0-47] >on2.out &&
	grep -F "send(p0): '"'"'olOn all" on2.out &&
	grep -F "send(p1): '"'"'olOn all" on2.out
'
test_expect_success 'powerman -q shows all on' '
	$powerman -h $testaddr -q >query5.out &&
	makeoutput "t[0-47]" "" "" >query5.exp &&
	test_cmp query5.exp query5.out
'
test_expect_success 'powerman -0 t[0-47] works' '
	$powerman -h $testaddr -0 t[0-47] >off2.out &&
	echo Command completed successfully >off2.exp &&
	test_cmp off2.exp off2.out
'
test_expect_success 'powerman -q shows all off' '
	$powerman -h $testaddr -q >query6.out &&
	makeoutput "" "t[0-47]" "" >query6.exp &&
	test_cmp query6.exp query6.out
'
test_expect_success 'stop powerman daemon' '
	kill -15 $(cat powermand.pid) &&
	wait
'

test_done

# vi: set ft=sh
