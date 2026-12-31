#!/bin/sh

test_description='Drive powerman with the fence_powerman Pacemaker agent'

. `dirname $0`/sharness.sh

if ! test_have_prereq PYSIM; then
	skip_all='python >= 3.6 is needed for device simulators'
	test_done
fi

# fence_powerman comes from ClusterLabs fence-agents, not from this project.
# Set FENCE_POWERMAN to test a copy that is not installed.
if test -z "$FENCE_POWERMAN"; then
	FENCE_POWERMAN=$(command -v fence_powerman) \
		|| FENCE_POWERMAN=/usr/sbin/fence_powerman
fi
if ! "$FENCE_POWERMAN" -o metadata >/dev/null 2>&1; then
	skip_all='fence_powerman is not installed or does not run'
	test_done
fi

powermand=$SHARNESS_BUILD_DIRECTORY/src/powerman/powermand
powerman=$SHARNESS_BUILD_DIRECTORY/src/powerman/powerman
vpcd="$pmsim virtual"
vpcdev=$SHARNESS_TEST_SRCDIR/etc/vpc.dev

# Use port = 11000 + test number
# That way there won't be port conflicts with make -j
testport=11043
testaddr=localhost:$testport

makeoutput() {
	printf "on:      %s\n" $1
	printf "off:     %s\n" $2
	printf "unknown: %s\n" $3
}

# Run fence_powerman with name=value options on stdin, which is how
# Pacemaker runs fence agents.  The agent refuses --plug on the command line
# unless --port-as-ip is also given, so stdin is the only way to name a node.
# Set delay and power_wait to 0, since they default to 3 seconds each.
fence() {
	{
		echo "ip=localhost"
		echo "ipport=$testport"
		echo "powerman_path=$powerman"
		echo "delay=0"
		echo "power_wait=0"
		for opt in "$@"; do
			echo "$opt"
		done
	} | "$FENCE_POWERMAN"
}

test_expect_success 'create test powerman.conf' '
	cat >powerman.conf <<-EOT
	include "$vpcdev"
	listen "$testaddr"
	device "test0" "vpc" "$vpcd |&"
	node "t[0-15]" "test0"
	EOT
'
test_expect_success 'start powerman daemon and wait for it to start' '
	$powermand -c powerman.conf &
	echo $! >powermand.pid &&
	$powerman --retry-connect=100 --server-host=$testaddr -q >/dev/null
'
test_expect_success 'monitor succeeds when powermand is running' '
	fence action=monitor
'
test_expect_success 'status of an off node exits 2 and says OFF' '
	test_expect_code 2 fence action=status plug=t1 >status1.out &&
	grep "Status: OFF" status1.out
'
test_expect_success 'on turns the node on' '
	fence action=on plug=t1 &&
	$powerman -h $testaddr -q >query1.out &&
	makeoutput "t1" "t[0,2-15]" "" >query1.exp &&
	test_cmp query1.exp query1.out
'
test_expect_success 'status of an on node exits 0 and says ON' '
	fence action=status plug=t1 >status2.out &&
	grep "Status: ON" status2.out
'
test_expect_success 'off turns the node off' '
	fence action=off plug=t1 &&
	$powerman -h $testaddr -q >query2.out &&
	makeoutput "" "t[0-15]" "" >query2.exp &&
	test_cmp query2.exp query2.out
'
test_expect_success 'reboot leaves an off node on' '
	fence action=reboot plug=t1 &&
	$powerman -h $testaddr -q >query3.out &&
	makeoutput "t1" "t[0,2-15]" "" >query3.exp &&
	test_cmp query3.exp query3.out
'
test_expect_success 'reboot leaves an on node on' '
	fence action=reboot plug=t1 &&
	$powerman -h $testaddr -q >query4.out &&
	test_cmp query3.exp query4.out
'
test_expect_success 'status of an unknown node fails' '
	test_must_fail fence action=status plug=nosuch
'
test_expect_success 'off of an unknown node fails' '
	test_must_fail fence action=off plug=nosuch
'
# The agent fails on these, so they are expected failures for now:
# - list and list-status split the bytes output of pm with a str separator
# - --plug is refused on the command line without --port-as-ip, which
#   would then use the plug name as the powermand host
test_expect_failure 'list shows the nodes' '
	fence action=list >list.out &&
	grep "^t1," list.out &&
	test $(wc -l <list.out) -eq 16
'
test_expect_failure 'list-status shows the node state' '
	fence action=list-status >liststatus.out &&
	grep "^t1,t1,on$" liststatus.out &&
	grep "^t2,t2,off$" liststatus.out
'
test_expect_failure 'status works with options on the command line' '
	"$FENCE_POWERMAN" --ip=localhost --ipport=$testport \
		--powerman-path=$powerman --delay=0 --power-wait=0 \
		--plug=t1 --action=status >status3.out &&
	grep "Status: ON" status3.out
'
test_expect_success 'stop powerman daemon' '
	kill -15 $(cat powermand.pid) &&
	wait
'
test_expect_success 'monitor fails when powermand is not running' '
	test_must_fail fence action=monitor
'

test_done

# vi: set ft=sh
