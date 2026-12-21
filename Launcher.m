#include <stdlib.h>
#import <Cocoa/Cocoa.h>
#include <unistd.h>
#include <stdio.h>
int main(void) {
    @autoreleasepool {
        NSString *resources = NSBundle.mainBundle.resourcePath;
        NSString *marker = [resources stringByAppendingPathComponent:@"SafelightBeta"];
        NSString *root = [[NSString stringWithContentsOfFile:marker encoding:NSUTF8StringEncoding error:nil] stringByTrimmingCharactersInSet:NSCharacterSet.newlineCharacterSet];
        NSString *log = [NSHomeDirectory() stringByAppendingPathComponent:@"Library/Application Support/Safelight/launch.log"];
        if (root.length && chdir(root.fileSystemRepresentation)==0) {
            freopen(log.fileSystemRepresentation,"a",stderr);
            freopen(log.fileSystemRepresentation,"a",stdout);
            unsetenv("PYTHONHOME"); unsetenv("PYTHONPATH"); unsetenv("QT_PLUGIN_PATH");
            execl(".venv/bin/python",".venv/bin/python","safelight_desktop.py",(char *)0);
        }
        [NSApplication sharedApplication];
        NSAlert *a = [[NSAlert alloc] init];
        a.messageText = @"Safelight could not find its local runtime.";
        a.informativeText = @"Reopen Install.command to rebuild Safelight.";
        [a runModal];
    }
    return 1;
}
