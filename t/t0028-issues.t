#!/bin/sh

test_description='Check that fixes to issues stay fixed'

. `dirname $0`/sharness.sh

powermand=$SHARNESS_BUILD_DIRECTORY/src/powerman/powermand
powerman=$SHARNESS_BUILD_DIRECTORY/src/powerman/powerman
devicesdir=$SHARNESS_TEST_SRCDIR/../etc/devices
simdir=$SHARNESS_BUILD_DIRECTORY/t/simulators
vpcd=$simdir/vpcd
vpcdev=$SHARNESS_TEST_SRCDIR/etc/vpc.dev

# Use port = 11000 + test number
# That way there won't be port conflicts with make -j
testaddr=localhost:11028


makeoutput() {
	printf "on:      %s\n" $1
	printf "off:     %s\n" $2
	printf "unknown: %s\n" $3
}

# https://code.google.com/archive/p/powerman/issues/3
test_expect_success 'gc#3: make bad config to check error has correct line no' '
	cat >powerman_gc3.dev<<-EOT &&
	# 1
	# 2
	# 3
	# 4
	syntaxerror # 5
	# 6
	# 7
	EOT
	cat >powerman_gc3.conf <<-EOT2
	# comment
	include "$vpcdev"
	# comment
	include "powerman_gc3.dev"
	EOT2
'
test_expect_success 'gc#3: correct line number is called out' '
	test_must_fail $powermand -Y -c powerman_gc3.conf 2>gc3.err &&
	grep "parse error: powerman_gc3.dev::5" gc3.err
'

# https://code.google.com/archive/p/powerman/issues/34
test_expect_success 'gc#34: create config that triggered duplicate node name' '
	cat >powerman_gc34.conf <<-EOT
	listen "$testaddr"
	include "$vpcdev"
	device "linkfarm" "vpc" "$vpcd |&"
	device "mds" "vpc" "$vpcd |&"
	node "widow-mds" "linkfarm" "1"
	node "widow-mds[0-3]" "mds" "[2-5]"
	EOT
'
test_expect_success 'gc#34: powermand starts ok' '
	$powermand -Y -c powerman_gc34.conf &
	echo $! >powermand_gc34.pid &&
	$powerman --retry-connect=100 --server-host=$testaddr -q
'
test_expect_success 'gc#34: stop powerman daemon' '
	kill -15 $(cat powermand_gc34.pid) &&
	wait
'

# https://code.google.com/archive/p/powerman/issues/35
test_expect_success 'gc#35: create another config that triggered duplicate node name' '
	cat >powerman_gc35.conf <<-EOT
	listen "$testaddr"
	include "$vpcdev"
	device "pdu1" "vpc" "$vpcd |&"
	node "corn1-p2" "pdu1" "1"
	node "corn2" "pdu1" "2"
	EOT
'
test_expect_success 'gc#35: powermand starts ok' '
	$powermand -Y -c powerman_gc35.conf &
	echo $! >powermand_gc35.pid &&
	$powerman --retry-connect=100 --server-host=$testaddr -q
'
test_expect_success 'gc#35: stop powerman daemon' '
	kill -15 $(cat powermand_gc35.pid) &&
	wait
'

# chaos/powerman#14
# N.B. --auth-failure will make the first node report "password verification
# timeout", which should lead to unknown state
test_expect_success 'issue#14: create config for ipmipower auth parse error' '
	cat >powerman_issue14.conf <<-EOT
	listen "$testaddr"
	include "$devicesdir/ipmipower.dev"
	device "d0" "ipmipower" "$simdir/ipmipower --auth-failure -h t[0-15] |&"
	node "t[0-15]" "d0"
	EOT
'
test_expect_success 'issue#14: powermand starts ok and answers query' '
	$powermand -Y -c powerman_issue14.conf &
	echo $! >powermand_issue14.pid &&
	$powerman --retry-connect=100 --server-host=$testaddr -q >issue14.out
'
test_expect_success 'issue#14: power state of auth failure node is unknown' '
	makeoutput "" "t[1-15]" "t0" >issue14.exp &&
	test_cmp issue14.exp issue14.out
'
test_expect_success 'issue#14: stop powerman daemon' '
	kill -15 $(cat powermand_issue14.pid) &&
	wait
'

# chaos/powerman#219
# setplugstate and setresult are allowed in any script, but the login
# and ping actions that powermand queues on its own have no arglist.
test_expect_success 'issue#219: create device with setresult, setplugstate in login' '
	cat >issue219_login.dev <<-EOT
	specification "vpc219login" {
		timeout 5.0
		plug name { "0" "1" }
		script login {
			send "login\n"
			expect "[0-9]* OK\n"
			expect "[0-9]* vpc> "
			send "stat 1\n"
			expect "plug ([0-9]+): (ON|OFF|ERROR)\n"
			setresult \$1 \$2 success="OFF"
			expect "[0-9]* OK\n"
			expect "[0-9]* vpc> "
			send "stat 0\n"
			expect "plug [0-9]+: (ON|OFF|ERROR)\n"
			setplugstate "0" \$1 on="ON" off="OFF"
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
	}
	EOT
	cat >powerman_issue219_login.conf <<-EOT
	listen "$testaddr"
	include "issue219_login.dev"
	device "d0" "vpc219login" "$vpcd |&"
	node "t[0-1]" "d0" "[0-1]"
	EOT
'
test_expect_success 'issue#219: powermand starts ok and answers query' '
	$powermand -Y -c powerman_issue219_login.conf &
	echo $! >powermand_issue219_login.pid &&
	$powerman --retry-connect=100 --server-host=$testaddr -q >issue219_login.out &&
	makeoutput "" "t[0-1]" "" >issue219_login.exp &&
	test_cmp issue219_login.exp issue219_login.out
'
test_expect_success 'issue#219: stop powerman daemon' '
	kill -15 $(cat powermand_issue219_login.pid) &&
	wait
'
test_expect_success 'issue#219: create device with setplugstate in ping' '
	cat >issue219_ping.dev <<-EOT
	specification "vpc219ping" {
		timeout 5.0
		pingperiod 0.1
		plug name { "0" "1" }
		script login {
			send "login\n"
			expect "[0-9]* OK\n"
			expect "[0-9]* vpc> "
		}
		script ping {
			send "stat 0\n"
			expect "plug ([0-9]+): (ON|OFF|ERROR)\n"
			setplugstate \$1 \$2 on="ON" off="OFF"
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
	}
	EOT
	cat >powerman_issue219_ping.conf <<-EOT
	listen "$testaddr"
	include "issue219_ping.dev"
	device "d0" "vpc219ping" "$vpcd |&"
	node "t[0-1]" "d0" "[0-1]"
	EOT
'
test_expect_success 'issue#219: powermand starts ok and survives pings' '
	$powermand -Y -c powerman_issue219_ping.conf &
	echo $! >powermand_issue219_ping.pid &&
	$powerman --retry-connect=100 --server-host=$testaddr -q &&
	sleep 1 &&
	$powerman --server-host=$testaddr -q >issue219_ping.out &&
	makeoutput "" "t[0-1]" "" >issue219_ping.exp &&
	test_cmp issue219_ping.exp issue219_ping.out
'
test_expect_success 'issue#219: stop powerman daemon' '
	kill -15 $(cat powermand_issue219_ping.pid) &&
	wait
'

# chaos/powerman#165
# send strings were used as printf formats, so any % sequence other
# than a single %s read arguments that were not there.  Now %s is
# replaced by the target, %% by %, and anything else is sent as is.
# d0 has % sequences in its status script.  d1 has %s in its login
# script, where there is no target.
test_expect_success 'issue#165: create devices with % sequences in send' '
	cat >issue165.dev <<-EOT
	specification "vpc165" {
		timeout 5.0
		plug name { "0" "1" }
		script login {
			send "login\n"
			expect "[0-9]* OK\n"
			expect "[0-9]* vpc> "
		}
		script status {
			send "stat %s %d%n%x%%%s\n"
			expect "plug ([0-9]+): (ON|OFF|ERROR)\n"
			setplugstate \$1 \$2 on="ON" off="OFF"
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
	}
	specification "vpc165login" {
		timeout 5.0
		plug name { "0" "1" }
		script login {
			send "login%s\n"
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
	}
	EOT
	cat >powerman_issue165.conf <<-EOT
	listen "$testaddr"
	include "issue165.dev"
	device "d0" "vpc165" "$vpcd |&"
	device "d1" "vpc165login" "$vpcd |&"
	node "t[0-1]" "d0" "[0-1]"
	node "t[2-3]" "d1" "[0-1]"
	EOT
'
test_expect_success 'issue#165: start powerman daemon' '
	$powermand -Y -c powerman_issue165.conf &
	echo $! >powermand_issue165.pid &&
	$powerman --retry-connect=100 --server-host=$testaddr -d
'
test_expect_success 'issue#165: %s, %% and other % sequences are sent correctly' '
	$powerman --server-host=$testaddr -T -q t1 >issue165.out &&
	grep -F "send(d0): " issue165.out >issue165.send &&
	grep -F "stat 1 %d%n%x%1" issue165.send &&
	grep "^off: *t1$" issue165.out
'
test_expect_success 'issue#165: %s with no target is replaced by nothing' '
	$powerman --server-host=$testaddr -q t[2-3] >issue165_login.out &&
	makeoutput "" "t[2-3]" "" >issue165_login.exp &&
	test_cmp issue165_login.exp issue165_login.out
'
test_expect_success 'issue#165: stop powerman daemon' '
	kill -15 $(cat powermand_issue165.pid) &&
	wait
'

# chaos/powerman#205
# Two aliases for the same blade, as when each compute node name maps
# to the blade it lives on.  Naming both should act on the blade once
# and report it once.
test_expect_success 'issue#205: create config with aliases for one blade' '
	cat >powerman_issue205.conf <<-EOT
	listen "$testaddr"
	include "$vpcdev"
	device "d0" "vpc" "$vpcd |&"
	node "blade[0-1]" "d0" "[0-1]"
	alias "tblade0" "blade0"
	alias "tblade1" "blade0"
	alias "tblade2" "blade1"
	alias "tblade3" "blade1"
	EOT
'
test_expect_success 'issue#205: start powerman daemon' '
	$powermand -Y -c powerman_issue205.conf &
	echo $! >powermand_issue205.pid &&
	$powerman --retry-connect=100 --server-host=$testaddr -d
'
test_expect_success 'issue#205: on tblade[0-3] sends one command per blade' '
	$powerman --server-host=$testaddr -T -1 tblade[0-3] >issue205_on.out &&
	grep -F "send(d0): '"'"'on [0-1]" issue205_on.out
'
test_expect_success 'issue#205: query tblade[0-1] reports blade0 once' '
	$powerman --server-host=$testaddr -q tblade[0-1] >issue205_query.out &&
	makeoutput "blade0" "" "" >issue205_query.exp &&
	test_cmp issue205_query.exp issue205_query.out
'
test_expect_success 'issue#205: stop powerman daemon' '
	kill -15 $(cat powermand_issue205.pid) &&
	wait
'

test_done

# vi: set ft=sh
