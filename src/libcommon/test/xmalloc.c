/************************************************************\
 * Copyright (C) 2026 The Regents of the University of California.
 * (c.f. DISCLAIMER, COPYING)
 *
 * This file is part of PowerMan, a remote power management program.
 * For details, see https://github.com/chaos/powerman.
 *
 * SPDX-License-Identifier: GPL-2.0-or-later
\************************************************************/

#ifdef HAVE_CONFIG_H
#include "config.h"
#endif
#include <stdlib.h>
#include <string.h>

#include "tap.h"
#include "xmalloc.h"

int
main(int argc, char *argv[])
{
    char *s;
    char *big;
    size_t biglen = 4096;

    plan(NO_PLAN);

    s = xasprintf("%s/%s:%d", "foo", "bar", 42);
    is(s, "foo/bar:42",
        "xasprintf formats a short string");
    xfree(s);

    s = xasprintf("%s", "");
    is(s, "",
        "xasprintf handles an empty result");
    xfree(s);

    big = xmalloc(biglen + 1);
    memset(big, 'x', biglen);
    s = xasprintf("<%s>", big);
    ok(s != NULL && strlen(s) == biglen + 2
        && s[0] == '<' && s[biglen + 1] == '>'
        && strspn(s + 1, "x") == biglen,
        "xasprintf handles a result longer than any internal chunk");
    xfree(s);
    xfree(big);

    done_testing();
}

/*
 * vi:tabstop=4 shiftwidth=4 expandtab
 */
