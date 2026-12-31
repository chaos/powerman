#!/bin/sh

test_description='Cover ifon and ifoff script statements'

. `dirname $0`/sharness.sh

powermand=$SHARNESS_BUILD_DIRECTORY/src/powerman/powermand
powerman=$SHARNESS_BUILD_DIRECTORY/src/powerman/powerman
simdir=$SHARNESS_BUILD_DIRECTORY/t/simulators
vpcd=$simdir/vpcd

# Use port = 11000 + test number
# That way there won't be port conflicts with make -j
testaddr=localhost:11041

makeoutput() {
	printf "on:      %s\n" $1
	printf "off:     %s\n" $2
	printf "unknown: %s\n" $3
}

# The on and off scripts query the plug first, then only send the
# command if the plug is not already in the requested state.  The simulator
# is run with --bad-plug=1, so plug 1's state is unknown, and neither block
# should run.
test_expect_success 'create device that uses ifon and ifoff' '
	cat >ifonoff.dev <<-EOT
	specification "vpcifonoff" {
		timeout 5.0
		plug name { "0" "1" }
		script login {
			send "login\n"
			expect "[0-9]* OK\n"
			expect "[0-9]* vpc> "
		}
		script status_all {
			send "stat *\n"
			foreachplug {
				expect "plug ([0-9]+): (ON|OFF|ERROR)\n"
				setplugstate \$1 \$2 on="ON" off="OFF"
			}
			expect "[0-9]* OK\n"
			expect "[0-9]* vpc> "
		}
		script on {
			send "stat %s\n"
			expect "plug ([0-9]+): (ON|OFF|ERROR)\n"
			setplugstate \$1 \$2 on="ON" off="OFF"
			expect "[0-9]* OK\n"
			expect "[0-9]* vpc> "
			ifoff {
				send "on %s\n"
				expect "([0-9]+): (OK|ERROR)\n"
				expect "[0-9]* OK\n"
				expect "[0-9]* vpc> "
			}
		}
		script off {
			send "stat %s\n"
			expect "plug ([0-9]+): (ON|OFF|ERROR)\n"
			setplugstate \$1 \$2 on="ON" off="OFF"
			expect "[0-9]* OK\n"
			expect "[0-9]* vpc> "
			ifon {
				send "off %s\n"
				expect "([0-9]+): (OK|ERROR)\n"
				expect "[0-9]* OK\n"
				expect "[0-9]* vpc> "
			}
		}
	}
	EOT
	cat >powerman.conf <<-EOT
	listen "$testaddr"
	include "ifonoff.dev"
	device "d0" "vpcifonoff" "$vpcd --bad-plug=1 |&"
	node "t[0-1]" "d0" "[0-1]"
	EOT
'
test_expect_success 'start powerman daemon' '
	$powermand -Y -c powerman.conf &
	echo $! >powermand.pid &&
	$powerman --retry-connect=100 --server-host=$testaddr -d
'
test_expect_success 'on runs the ifoff block when the plug is off' '
	$powerman --server-host=$testaddr -T -1 t0 >on1.out &&
	grep -F "send(d0): '"'"'on 0" on1.out
'
test_expect_success 'plug is now on' '
	$powerman --server-host=$testaddr -q t0 >query1.out &&
	makeoutput "t0" "" "" >query1.exp &&
	test_cmp query1.exp query1.out
'
test_expect_success 'on skips the ifoff block when the plug is on' '
	$powerman --server-host=$testaddr -T -1 t0 >on2.out &&
	grep -F "send(d0): '"'"'stat 0" on2.out &&
	test_must_fail grep -F "send(d0): '"'"'on 0" on2.out
'
test_expect_success 'off runs the ifon block when the plug is on' '
	$powerman --server-host=$testaddr -T -0 t0 >off1.out &&
	grep -F "send(d0): '"'"'off 0" off1.out
'
test_expect_success 'plug is now off' '
	$powerman --server-host=$testaddr -q t0 >query2.out &&
	makeoutput "" "t0" "" >query2.exp &&
	test_cmp query2.exp query2.out
'
test_expect_success 'off skips the ifon block when the plug is off' '
	$powerman --server-host=$testaddr -T -0 t0 >off2.out &&
	grep -F "send(d0): '"'"'stat 0" off2.out &&
	test_must_fail grep -F "send(d0): '"'"'off 0" off2.out
'
test_expect_success 'on fails without running ifoff block if state is unknown' '
	test_must_fail $powerman --server-host=$testaddr -T -1 t1 >on3.out &&
	grep -F "send(d0): '"'"'stat 1" on3.out &&
	test_must_fail grep -F "send(d0): '"'"'on 1" on3.out
'
test_expect_success 'off fails without running ifon block if state is unknown' '
	test_must_fail $powerman --server-host=$testaddr -T -0 t1 >off3.out &&
	grep -F "send(d0): '"'"'stat 1" off3.out &&
	test_must_fail grep -F "send(d0): '"'"'off 1" off3.out
'
test_expect_success 'unknown state is reported as such' '
	grep "d0: plug state is unknown" off3.out
'
test_expect_success 'on with one unknown plug still turns on the other' '
	test_must_fail $powerman --server-host=$testaddr -1 t[0-1] &&
	$powerman --server-host=$testaddr -q >query3.out &&
	makeoutput "t0" "" "t1" >query3.exp &&
	test_cmp query3.exp query3.out
'
test_expect_success 'stop powerman daemon' '
	kill -15 $(cat powermand.pid) &&
	wait
'

test_done

# vi: set ft=sh
