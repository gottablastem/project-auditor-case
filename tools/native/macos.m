// Project Auditor: native per-user launcher. No shell, service or privileged helper.
#import <AppKit/AppKit.h>
#import <CommonCrypto/CommonDigest.h>
#include <unistd.h>
#include <string.h>

static NSString *const title = @"Project Auditor 3.0.2";
static NSString *const wheelHash = @"@WHEEL@";

static NSString *digest(NSString *path) {
    NSData *data = [NSData dataWithContentsOfFile:path];
    if (!data || data.length > 1024 * 1024) return nil;
    unsigned char hash[CC_SHA256_DIGEST_LENGTH];
    CC_SHA256(data.bytes, (CC_LONG)data.length, hash);
    NSMutableString *result = [NSMutableString string];
    for (unsigned i = 0; i < sizeof(hash); ++i) [result appendFormat:@"%02x", hash[i]];
    return result;
}

static BOOL valid(NSString *resources) {
    NSDictionary *items = @{
        @"project_auditor-3.0.2-py3-none-any.whl": wheelHash,
        @"prepare.py": @"@BOOTSTRAP@", @"NOTICE.txt": @"@NOTICE@",
        @"LICENSE": @"@LEGAL@", @"OFL": @"@FONTLICENSE@"
    };
    for (NSString *name in items)
        if (![digest([resources stringByAppendingPathComponent:name]) isEqualToString:items[name]])
            return NO;
    return YES;
}

static BOOL message(NSString *body, BOOL confirm) {
    NSAlert *alert = [[NSAlert alloc] init];
    alert.messageText = title;
    alert.informativeText = body;
    [alert addButtonWithTitle:confirm ? @"Cancel" : @"OK"];
    if (confirm) [alert addButtonWithTitle:@"Install dependencies"];
    return [alert runModal] == NSAlertSecondButtonReturn;
}

static NSTask *task(NSString *exe, NSArray *args, NSString *folder, BOOL smoke) {
    NSTask *child = [[NSTask alloc] init];
    child.executableURL = [NSURL fileURLWithPath:exe];
    child.currentDirectoryURL = [NSURL fileURLWithPath:folder isDirectory:YES];
    child.arguments = args;
    NSDictionary *original = NSProcessInfo.processInfo.environment;
    NSMutableDictionary *env = [NSMutableDictionary dictionary];
    for (NSString *name in @[@"HOME", @"USER", @"LOGNAME", @"TMPDIR", @"LANG", @"LC_CTYPE"])
        if (original[name]) env[name] = original[name];
    env[@"PATH"] = @"/usr/bin:/bin:/usr/sbin:/sbin";
    if (smoke && [original[@"QT_QPA_PLATFORM"] isEqualToString:@"offscreen"])
        env[@"QT_QPA_PLATFORM"] = @"offscreen";
    child.environment = env;
    child.standardInput = NSFileHandle.fileHandleWithNullDevice;
    child.standardOutput = NSFileHandle.fileHandleWithNullDevice;
    child.standardError = NSFileHandle.fileHandleWithNullDevice;
    return child;
}

static int launch(NSString *folder, BOOL smoke) {
    if (![NSFileManager.defaultManager fileExistsAtPath:
        [folder stringByAppendingPathComponent:@"pyvenv.cfg"]]) return 2;
    NSString *python = [folder stringByAppendingPathComponent:@"bin/python"];
    NSArray *args = smoke ? @[@"-I", @"-m", @"project_auditor", @"--smoke-test"] :
                            @[@"-I", @"-m", @"project_auditor"];
    NSTask *child = task(python, args, folder, smoke);
    if (![child launchAndReturnError:NULL]) return 3;
    if (!smoke) return 0;
    [child waitUntilExit];
    return child.terminationStatus;
}

static int prepare(NSString *folder, NSString *resources) {
    NSOpenPanel *panel = [NSOpenPanel openPanel];
    panel.message = @"Choose your arm64 CPython 3.12-3.14 interpreter from python.org.";
    panel.directoryURL = [NSURL fileURLWithPath:@"/Library/Frameworks/Python.framework/Versions"];
    panel.allowsMultipleSelection = NO;
    panel.canChooseDirectories = NO;
    if ([panel runModal] != NSModalResponseOK) return 1;
    NSString *python = panel.URL.path;
    if (![@[@"python3", @"python3.12", @"python3.13", @"python3.14"]
          containsObject:python.lastPathComponent] ||
        ![NSFileManager.defaultManager isExecutableFileAtPath:python]) {
        message(@"Select the Python executable inside its bin folder.", NO);
        return 2;
    }
    NSString *info = [NSString stringWithFormat:
        @"Use %@ to create the private environment and download dependencies including Qt "
        @"and WebEngine from PyPI? PyPI receives package requests and your IP address. "
        @"No projects are uploaded. Allow several GB of space. See NOTICE.txt for terms.", python];
    if (!message(info, YES)) return 1;
    NSTask *child = task(python,
        @[@"-I", @"-S", @"prepare.py", @"--install-from-pypi", folder], resources, NO);
    NSAlert *progress = [[NSAlert alloc] init];
    progress.messageText = @"Preparing Project Auditor…";
    progress.informativeText = @"Installing the approved dependencies. This may take a few minutes.";
    [progress addButtonWithTitle:@"Please wait"].enabled = NO;
    NSWindow *window = progress.window;
    child.terminationHandler = ^(NSTask *completed) {
        dispatch_async(dispatch_get_main_queue(), ^{
            [NSApp stopModalWithCode:completed.terminationStatus];
        });
    };
    if (![child launchAndReturnError:NULL]) return 3;
    NSInteger result = [NSApp runModalForWindow:window];
    [window orderOut:nil];
    if (result != 0)
        message(@"Setup failed. Check your Python version, network, free space and NOTICE.txt.", NO);
    return result == 0 ? 0 : 4;
}

int main(int argc, const char *argv[]) {
    @autoreleasepool {
        NSString *resources = NSBundle.mainBundle.resourcePath;
        BOOL verified = resources && valid(resources);
        // Explicit verification runs without GUI, installation or pip.
        if (argc == 2 && !strcmp(argv[1], "--verify")) return verified ? 0 : 2;
        if (verified && argc == 3 && !strcmp(argv[1], "--smoke-test") && argv[2][0] == '/')
            return launch([NSString stringWithUTF8String:argv[2]], YES);
        if (argc != 1) return 2;
        [NSApplication sharedApplication];
        [NSApp setActivationPolicy:NSApplicationActivationPolicyRegular];
        [NSApp activateIgnoringOtherApps:YES];
        if (!verified || !geteuid()) {
            message(@"Check the app files and run as a standard user.", NO);
            return 2;
        }
        if ([NSBundle.mainBundle.bundlePath hasPrefix:@"/Volumes/"]) {
            message(@"Copy Project Auditor.app to your user Applications folder before opening.", NO);
            return 2;
        }
        NSString *folder = [NSHomeDirectory() stringByAppendingPathComponent:
            @"Library/Application Support/Project Auditor/Runtime/3.0.2"];
        if (![NSFileManager.defaultManager fileExistsAtPath:folder]) {
            int result = prepare(folder, resources);
            if (result) return result == 1 ? 0 : result;
        }
        NSString *marker = [folder stringByAppendingPathComponent:@"installed.sha256"];
        NSString *installed = [NSString stringWithContentsOfFile:marker
            encoding:NSASCIIStringEncoding error:NULL];
        if (![installed isEqualToString:wheelHash] || launch(folder, NO)) {
            message(@"Runtime missing, incomplete or moved. See NOTICE.txt.", NO);
            return 3;
        }
        return 0;
    }
}
