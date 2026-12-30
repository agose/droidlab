/*
 * minimal_su.c - a tiny su for DroidLab's root toggle.
 *
 * Behavior:
 *   su            -> become uid/gid 0 and exec an interactive shell
 *   su -c "<cmd>" -> become uid/gid 0 and exec "<cmd>" via sh -c
 *   su <uid> ...  -> become that uid (numeric) then exec shell/args
 *
 * It relies on the file carrying the setuid bit (chmod 06755) and being owned
 * by root, which DroidLab sets on install. This is a toggle/testing su, not a
 * policy-enforcing Superuser daemon. For a managed-prompt experience, replace
 * with a Magisk-extracted su (see bin/README.md).
 *
 * Build is handled by droidlab/subuild.py via the Android NDK:
 *   <ndk>/.../aarch64-linux-android29-clang -static -O2 -s -o su-arm64 minimal_su.c
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <sys/types.h>

int main(int argc, char **argv) {
    uid_t target_uid = 0;
    gid_t target_gid = 0;
    int argi = 1;

    /* Optional leading numeric uid: `su 0` / `su 2000` */
    if (argi < argc && argv[argi][0] >= '0' && argv[argi][0] <= '9') {
        target_uid = (uid_t)atoi(argv[argi]);
        target_gid = (gid_t)target_uid;
        argi++;
    }

    /* Elevate. setgid before setuid so we don't lose the privilege to do it. */
    if (setgid(target_gid) != 0) {
        perror("su: setgid");
        return 1;
    }
    if (setuid(target_uid) != 0) {
        perror("su: setuid");
        return 1;
    }

    const char *shell = "/system/bin/sh";

    /* `su -c "cmd"` */
    if (argi < argc && strcmp(argv[argi], "-c") == 0) {
        argi++;
        if (argi >= argc) {
            fprintf(stderr, "su: -c requires an argument\n");
            return 1;
        }
        /* Join remaining args into one command string. */
        size_t len = 0;
        for (int i = argi; i < argc; i++) len += strlen(argv[i]) + 1;
        char *cmd = (char *)malloc(len + 1);
        if (!cmd) { perror("su: malloc"); return 1; }
        cmd[0] = '\0';
        for (int i = argi; i < argc; i++) {
            strcat(cmd, argv[i]);
            if (i + 1 < argc) strcat(cmd, " ");
        }
        execl(shell, "sh", "-c", cmd, (char *)NULL);
        perror("su: execl -c");
        free(cmd);
        return 1;
    }

    /* Plain interactive shell (or `su <uid>` then shell). */
    execl(shell, "sh", (char *)NULL);
    perror("su: execl");
    return 1;
}
