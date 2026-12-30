# libhostlist is copied from flux-core src/common/libhostlist at commit
# 275f4c9c9 (2026-11-24), with errno_safe.h from src/common/libutil.
# Only #include paths were changed.  Fix bugs in flux-core first, then
# copy the result here, so the two stay in sync.

AM_CFLAGS = @WARNING_CFLAGS@

# flux-core defines _GNU_SOURCE in config.h.  Older glibc (e.g. 2.35)
# declares asprintf(3) only when it is defined.
AM_CPPFLAGS = -D_GNU_SOURCE

noinst_LTLIBRARIES = libhostlist.la

libhostlist_la_SOURCES = \
	errno_safe.h \
	util.h \
	util.c \
	hostname.h \
	hostname.c \
	hostrange.h \
	hostrange.c \
	hostlist.h \
	hostlist.c

TESTS = \
	test_util.t \
	test_hostname.t \
	test_hostrange.t \
	test_hostlist.t

check_PROGRAMS = $(TESTS)

TEST_EXTENSIONS = .t
T_LOG_DRIVER = env AM_TAP_AWK='$(AWK)' $(SHELL) \
	$(top_srcdir)/config/tap-driver.sh

test_cppflags = \
	$(AM_CPPFLAGS) \
	-I$(top_srcdir)/src/libtap

test_ldadd = \
	$(builddir)/libhostlist.la \
	$(top_builddir)/src/libtap/libtap.la

test_util_t_CPPFLAGS = $(test_cppflags)
test_util_t_SOURCES = test/util.c
test_util_t_LDADD = $(test_ldadd)

test_hostname_t_CPPFLAGS = $(test_cppflags)
test_hostname_t_SOURCES = test/hostname.c
test_hostname_t_LDADD = $(test_ldadd)

test_hostrange_t_CPPFLAGS = $(test_cppflags)
test_hostrange_t_SOURCES = test/hostrange.c
test_hostrange_t_LDADD = $(test_ldadd)

test_hostlist_t_CPPFLAGS = $(test_cppflags)
test_hostlist_t_SOURCES = test/hostlist.c
test_hostlist_t_LDADD = $(test_ldadd)
