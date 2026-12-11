/* SPDX-License-Identifier: MIT */
/* Prepare the current Wine user's shortcut folders before vendor setup.
 * Resolve through Windows rather than guessing a profile path or editing its
 * known-folder registration. Never change folder locations or existing files.
 */
#define _WIN32_WINNT 0x0601
#include <windows.h>
#include <shlobj.h>
#include <knownfolders.h>
#include <stdio.h>
#include <stdlib.h>
#include <wchar.h>

/* Create and then verify the same flag-zero lookup used by the updater. */
static int prepare(REFKNOWNFOLDERID id, int taskbar)
{
    PWSTR path = NULL;
    HRESULT result = SHGetKnownFolderPath(id, KF_FLAG_CREATE, NULL, &path);
    if (FAILED(result)) {
        CoTaskMemFree(path);
        return 1;
    }
    if (taskbar) {
        size_t length = wcslen(path) + sizeof(L"\\TaskBar") / sizeof(wchar_t);
        wchar_t *child = calloc(length, sizeof(wchar_t));
        if (!child) {
            CoTaskMemFree(path);
            return 1;
        }
        swprintf(child, length, L"%ls\\TaskBar", path);
        if (!CreateDirectoryW(child, NULL) && GetLastError() != ERROR_ALREADY_EXISTS) {
            free(child);
            CoTaskMemFree(path);
            return 1;
        }
        DWORD attributes = GetFileAttributesW(child);
        free(child);
        if (attributes == INVALID_FILE_ATTRIBUTES || !(attributes & FILE_ATTRIBUTE_DIRECTORY)) {
            CoTaskMemFree(path);
            return 1;
        }
    }
    CoTaskMemFree(path);
    path = NULL;
    result = SHGetKnownFolderPath(id, 0, NULL, &path);
    CoTaskMemFree(path);
    return FAILED(result) ? 1 : 0;
}

int main(void)
{
    if (prepare(&FOLDERID_QuickLaunch, 0) ||
        prepare(&FOLDERID_UserPinned, 1) ||
        prepare(&FOLDERID_ImplicitAppShortcuts, 0)) {
        fputs("Cannot prepare private Windows shortcut folders.\n", stderr);
        return 1;
    }
    return 0;
}
