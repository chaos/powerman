/************************************************************\
 * Copyright (C) 2001 The Regents of the University of California.
 * (c.f. DISCLAIMER, COPYING)
 *
 * This file is part of PowerMan, a remote power management program.
 * For details, see https://github.com/chaos/powerman.
 *
 * SPDX-License-Identifier: GPL-2.0-or-later
\************************************************************/

#ifndef PM_XMALLOC_H
#define PM_XMALLOC_H

#include <stdarg.h>

char *xmalloc(int size);
char *xrealloc(char *item, int newsize);
void xfree(void *ptr);
char *xstrdup(const char *str);
int xmemory(void);

/* Allocate a formatted string, like asprintf(3).  Exit on failure.
 * Caller must free the result with xfree().
 */
char *xvasprintf(const char *fmt, va_list ap);
char *xasprintf(const char *fmt, ...)
    __attribute__ ((format (printf, 1, 2)));

#endif /* PM_XMALLOC_H */

/*
 * vi:tabstop=4 shiftwidth=4 expandtab
 */
