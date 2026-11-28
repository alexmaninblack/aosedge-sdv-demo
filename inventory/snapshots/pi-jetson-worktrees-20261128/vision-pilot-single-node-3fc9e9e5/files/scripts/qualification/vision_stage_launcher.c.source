/* SPDX-FileCopyrightText: 2026 maninblack
 * SPDX-License-Identifier: MIT
 * Temporary, fixed-entry profiler. No policy or product payload changes. */
#define _GNU_SOURCE
#include <grp.h>
#include <pwd.h>
#include <stdio.h>
#include <string.h>
#include <sys/prctl.h>
#include <sys/stat.h>
#include <unistd.h>

int main(int argc, char **argv) {
    const char *role = NULL, *user = NULL, *group = NULL;
    const char *base = strrchr(argv[0], '/');
    base = base ? base + 1 : argv[0];
    if (!strcmp(base,"camera")) role="camera";
    if (!strcmp(base,"ingress")) role="ingress";
    if (!strcmp(base,"exchange")) role="exchange";
    if (argc!=1 || !role) goto fail;
    user=!strcmp(role,"exchange")?"aos-vision-exchange":"aos-camera-access";
    group=!strcmp(role,"exchange")?"aos-vision-exchange":"aos-camera-read";
    struct passwd *u=getpwnam(user); struct group *g=getgrnam(group);
    if (!u || !g || !u->pw_uid || !g->gr_gid || getuid()!=u->pw_uid ||
        geteuid()!=u->pw_uid || getgid()!=g->gr_gid || getegid()!=g->gr_gid ||
        prctl(PR_SET_NO_NEW_PRIVS,1,0,0,0)) goto fail;
    const char *entry="/run/aos-vision-stage-profile/probe.py";
    struct stat s;
    if (lstat(entry,&s) || !S_ISREG(s.st_mode) || s.st_uid || (s.st_mode&0022)) goto fail;
    char *args[]={"/usr/bin/python3","-I","-B",(char *)entry,(char *)role,NULL};
    execv(args[0],args);
fail:
    fputs("VISION_STAGE_LAUNCH_REJECTED\n",stderr);return 1;
}
