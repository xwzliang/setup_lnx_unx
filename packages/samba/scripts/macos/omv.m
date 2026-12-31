// A single noninteractive check, launched periodically in the user's GUI session.
#import <Foundation/Foundation.h>
#import <NetFS/NetFS.h>
#include <sys/mount.h>
#include <sys/stat.h>
#include <unistd.h>

static const char target[] = "/Volumes/omv";
typedef enum { Missing, Mounted, Blocked } State;

static State inspect(const struct statfs *mounts, int count) {
    // Use the kernel's cached mount list. Probing a disconnected SMB directory
    // directly can hang while the SMB client is reconnecting.
    if (count <= 0) return Blocked;
    for (int i = 0; i < count; i++) {
        const struct statfs *fs = &mounts[i];
        if (strcmp(fs->f_mntonname, target)) continue;
        if (strcmp(fs->f_fstypename, "smbfs") || fs->f_owner != getuid()) return Blocked;
        NSString *source = @(fs->f_mntfromname);
        NSString *serverShare = [[source componentsSeparatedByString:@"@"] lastObject].lowercaseString;
        return [@[@"omv.local/omv", @"omv._smb._tcp.local/omv", @"omv/omv"]
                containsObject:serverShare] ? Mounted : Blocked;
    }
    return Missing;
}

static State currentState(void) {
    struct statfs *mounts = NULL;
    int count = getmntinfo(&mounts, MNT_NOWAIT);
    State state = inspect(mounts, count);
    if (state != Missing) return state;

    // Leave existing directories, files and dangling symlinks untouched.
    struct stat st;
    if (lstat(target, &st) == 0 || errno != ENOENT) return Blocked;
    return Missing;
}

static int reconnect(void) {
    State state = currentState();
    if (state == Mounted) return 0;
    if (state == Blocked) {
        NSLog(@"Cannot use %s safely. Check the mount table and path.", target);
        return 1;
    }

    NSLog(@"%s missing, requesting SMB mount", target);
    NSURL *url = [NSURL URLWithString:@"smb://omv.local/omv"];
    NSMutableDictionary *options = [NSMutableDictionary dictionary];
    options[(__bridge NSString *)kNAUIOptionKey] = (__bridge NSString *)kNAUIOptionNoUI;
    // Let NetAuth use the login Keychain and manage the mount point under /Volumes.
    int status = NetFSMountURLSync((__bridge CFURLRef)url, NULL,
        (__bridge CFStringRef)NSUserName(), NULL, (__bridge CFMutableDictionaryRef)options,
        NULL, NULL);
    if (currentState() != Mounted) {
        NSLog(@"%s still unavailable (NetFS status %d)", target, status);
        return 1;
    }
    NSLog(@"Restored %s", target);
    return 0;
}

int main(void) {
    @autoreleasepool {
        alarm(45);
        return reconnect();
    }
}
