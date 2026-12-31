// Exercise the production decision logic against a synthetic mount table.
#import <Foundation/Foundation.h>
#import <NetFS/NetFS.h>
#include <assert.h>
#include <sys/mount.h>
#include <sys/stat.h>

static struct statfs entry;
static int attempts;
static bool occupied;
static int fakeTable(struct statfs **out, int flags) {
    assert(flags == MNT_NOWAIT);
    *out = &entry;
    return 1;
}
static int fakeStat(const char *path, struct stat *st) {
    assert(!strcmp(path, "/Volumes/omv"));
    errno = ENOENT;
    return occupied ? 0 : -1;
}
static int fakeMount(CFURLRef url, CFURLRef path, CFStringRef user, CFStringRef password,
                     CFMutableDictionaryRef options, CFMutableDictionaryRef mount,
                     CFArrayRef *points) {
    assert(CFEqual(CFURLGetString(url), CFSTR("smb://omv.local/omv")));
    assert(!path && !password && user);
    assert(CFEqual(CFDictionaryGetValue(options, kNAUIOptionKey), kNAUIOptionNoUI));
    if (++attempts == 1) return EHOSTDOWN;
    strcpy(entry.f_mntonname, "/Volumes/omv");
    strcpy(entry.f_mntfromname, "//user@omv.local/omv");
    return 0;
}

#define getmntinfo fakeTable
#define lstat fakeStat
#define NetFSMountURLSync fakeMount
#define main agentMain
#include "omv.m"
#undef main

int main(void) {
    @autoreleasepool {
        assert(inspect(NULL, 0) == Blocked);
        entry.f_owner = getuid();
        strcpy(entry.f_fstypename, "smbfs");
        strcpy(entry.f_mntonname, "/Volumes/omv");
        strcpy(entry.f_mntfromname, "//user@omv._smb._tcp.local/omv");
        assert(reconnect() == 0);
        strcpy(entry.f_mntfromname, "//user@other.local/omv");
        assert(reconnect() == 1);
        strcpy(entry.f_mntonname, "/Volumes/omv-backup");
        occupied = true;
        assert(reconnect() == 1);
        assert(attempts == 0);
        occupied = false;
        assert(reconnect() == 1);
        assert(reconnect() == 0);
        assert(reconnect() == 0);
        assert(attempts == 2);
    }
    return 0;
}
