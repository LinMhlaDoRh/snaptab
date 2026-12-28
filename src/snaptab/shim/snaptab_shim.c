/*
 * SnapTab v1.1.0 Ultra-Fast Native Win32 CLI Shim (~2-4 ms cold start)
 *
 * Talks directly to warm SnapTab daemons (Browser 19223, Bridge 19225, Desktop UIA 19227)
 * over localhost WinHTTP with X-SnapTab-Token auth. Falls back transparently to
 * `python -m snaptab.cli` for cold daemon boot, Tier-0 web commands, or complex flags.
 */

#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <winhttp.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#pragma comment(lib, "winhttp.lib")

#define SNAPTAB_VERSION "1.1.0"
#define DEFAULT_BROWSER_PORT 19223
#define DEFAULT_BRIDGE_PORT  19225
#define DEFAULT_DESKTOP_PORT 19227

typedef struct {
    char *data;
    size_t len;
    size_t cap;
} StrBuf;

static void sb_init(StrBuf *sb) {
    sb->cap = 512;
    sb->len = 0;
    sb->data = (char *)malloc(sb->cap);
    if (sb->data) sb->data[0] = '\0';
}

static void sb_append_n(StrBuf *sb, const char *s, size_t n) {
    if (!sb->data) return;
    if (sb->len + n + 1 > sb->cap) {
        size_t ncap = sb->cap * 2;
        while (ncap < sb->len + n + 1) ncap *= 2;
        char *p = (char *)realloc(sb->data, ncap);
        if (!p) return;
        sb->data = p;
        sb->cap = ncap;
    }
    memcpy(sb->data + sb->len, s, n);
    sb->len += n;
    sb->data[sb->len] = '\0';
}

static void sb_append(StrBuf *sb, const char *s) {
    sb_append_n(sb, s, strlen(s));
}

static void sb_append_json_str(StrBuf *sb, const char *s) {
    sb_append_n(sb, "\"", 1);
    for (const unsigned char *p = (const unsigned char *)s; *p; ++p) {
        if (*p == '"') sb_append(sb, "\\\"");
        else if (*p == '\\') sb_append(sb, "\\\\");
        else if (*p == '\n') sb_append(sb, "\\n");
        else if (*p == '\r') sb_append(sb, "\\r");
        else if (*p == '\t') sb_append(sb, "\\t");
        else if (*p < 0x20) {
            char esc[8];
            snprintf(esc, sizeof(esc), "\\u%04x", (unsigned int)*p);
            sb_append(sb, esc);
        } else {
            sb_append_n(sb, (const char *)p, 1);
        }
    }
    sb_append_n(sb, "\"", 1);
}

static int read_auth_token(char *out, size_t out_sz) {
    DWORD env_len = GetEnvironmentVariableA("SNAPTAB_AUTH_TOKEN", out, (DWORD)out_sz);
    if (env_len > 0 && env_len < out_sz) {
        return 1;
    }
    char home[MAX_PATH];
    if (GetEnvironmentVariableA("USERPROFILE", home, MAX_PATH) == 0) return 0;
    char path[MAX_PATH];
    snprintf(path, sizeof(path), "%s\\.snaptab\\auth.token", home);
    HANDLE h = CreateFileA(path, GENERIC_READ, FILE_SHARE_READ | FILE_SHARE_WRITE, NULL, OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL, NULL);
    if (h == INVALID_HANDLE_VALUE) return 0;
    DWORD got = 0;
    BOOL ok = ReadFile(h, out, (DWORD)(out_sz - 1), &got, NULL);
    CloseHandle(h);
    if (!ok || got == 0) return 0;
    out[got] = '\0';
    while (got > 0 && (out[got - 1] == '\r' || out[got - 1] == '\n' || out[got - 1] == ' ')) {
        out[--got] = '\0';
    }
    return got > 0;
}

/* Returns: 0 = ok, 1 = daemon returned error, -1 = daemon unreachable (fallback to python) */
static int post_local_daemon(int port, const char *json_body, int want_json, const char *token) {
    HINTERNET hSession = WinHttpOpen(L"SnapTabShim/1.1", WINHTTP_ACCESS_TYPE_NO_PROXY, WINHTTP_NO_PROXY_NAME, WINHTTP_NO_PROXY_BYPASS, 0);
    if (!hSession) return -1;
    WinHttpSetTimeouts(hSession, 250, 500, 30000, 30000);

    HINTERNET hConnect = WinHttpConnect(hSession, L"127.0.0.1", (INTERNET_PORT)port, 0);
    if (!hConnect) { WinHttpCloseHandle(hSession); return -1; }

    HINTERNET hRequest = WinHttpOpenRequest(hConnect, L"POST", L"/", NULL, WINHTTP_NO_REFERER, WINHTTP_DEFAULT_ACCEPT_TYPES, 0);
    if (!hRequest) { WinHttpCloseHandle(hConnect); WinHttpCloseHandle(hSession); return -1; }

    wchar_t hdrs[1024];
    wchar_t wtok[256] = L"";
    if (token && token[0]) {
        MultiByteToWideChar(CP_UTF8, 0, token, -1, wtok, 256);
    }
    swprintf(hdrs, 1024,
        L"Content-Type: application/json\r\n"
        L"Accept: %ls\r\n"
        L"X-SnapTab-Token: %ls\r\n",
        want_json ? L"application/json" : L"text/plain",
        wtok);

    BOOL sent = WinHttpSendRequest(hRequest, hdrs, (DWORD)-1, (LPVOID)json_body, (DWORD)strlen(json_body), (DWORD)strlen(json_body), 0);
    if (!sent || !WinHttpReceiveResponse(hRequest, NULL)) {
        WinHttpCloseHandle(hRequest);
        WinHttpCloseHandle(hConnect);
        WinHttpCloseHandle(hSession);
        return -1;
    }

    DWORD status = 0, sz = sizeof(status);
    WinHttpQueryHeaders(hRequest, WINHTTP_QUERY_STATUS_CODE | WINHTTP_QUERY_FLAG_NUMBER, WINHTTP_HEADER_NAME_BY_INDEX, &status, &sz, WINHTTP_NO_HEADER_INDEX);

    wchar_t ok_hdr[16] = L"";
    DWORD ok_sz = sizeof(ok_hdr);
    int is_ok = (status >= 200 && status < 300);
    if (WinHttpQueryHeaders(hRequest, WINHTTP_QUERY_CUSTOM, L"X-SnapTab-Ok", ok_hdr, &ok_sz, WINHTTP_NO_HEADER_INDEX)) {
        if (ok_hdr[0] == L'0') is_ok = 0;
    }

    FILE *dest = is_ok ? stdout : stderr;
    char buf[8192];
    DWORD avail = 0;
    while (WinHttpQueryDataAvailable(hRequest, &avail) && avail > 0) {
        DWORD to_read = avail < sizeof(buf) ? avail : (DWORD)sizeof(buf);
        DWORD read_n = 0;
        if (!WinHttpReadData(hRequest, buf, to_read, &read_n) || read_n == 0) break;
        fwrite(buf, 1, read_n, dest);
    }
    if (want_json) fputc('\n', dest);
    fflush(dest);

    WinHttpCloseHandle(hRequest);
    WinHttpCloseHandle(hConnect);
    WinHttpCloseHandle(hSession);
    return is_ok ? 0 : 1;
}

static int fallback_to_python(int argc, char **argv) {
    StrBuf cmd;
    sb_init(&cmd);
    char py_exe[MAX_PATH];
    if (GetEnvironmentVariableA("SNAPTAB_PYTHON", py_exe, MAX_PATH) > 0) {
        sb_append(&cmd, "\"");
        sb_append(&cmd, py_exe);
        sb_append(&cmd, "\" -m snaptab.cli");
    } else {
        sb_append(&cmd, "python -m snaptab.cli");
    }
    for (int i = 1; i < argc; ++i) {
        sb_append(&cmd, " \"");
        for (const char *p = argv[i]; *p; ++p) {
            if (*p == '"') sb_append(&cmd, "\\\"");
            else sb_append_n(&cmd, p, 1);
        }
        sb_append(&cmd, "\"");
    }

    STARTUPINFOA si;
    PROCESS_INFORMATION pi;
    ZeroMemory(&si, sizeof(si));
    si.cb = sizeof(si);
    ZeroMemory(&pi, sizeof(pi));
    if (!CreateProcessA(NULL, cmd.data, NULL, NULL, TRUE, 0, NULL, NULL, &si, &pi)) {
        fprintf(stderr, "ERROR: Failed to launch Python fallback (%lu)\n", GetLastError());
        free(cmd.data);
        return 1;
    }
    WaitForSingleObject(pi.hProcess, INFINITE);
    DWORD code = 1;
    GetExitCodeProcess(pi.hProcess, &code);
    CloseHandle(pi.hProcess);
    CloseHandle(pi.hThread);
    free(cmd.data);
    return (int)code;
}

int main(int argc, char **argv) {
    SetConsoleOutputCP(CP_UTF8);

    if (argc == 2 && (strcmp(argv[1], "--version") == 0 || strcmp(argv[1], "-V") == 0)) {
        printf("snaptab %s\n", SNAPTAB_VERSION);
        return 0;
    }

    int port = DEFAULT_BROWSER_PORT;
    int port_explicit = 0;
    int want_json = 0;
    int is_attach = 0;
    int idx = 1;

    while (idx < argc && argv[idx][0] == '-') {
        if (strcmp(argv[idx], "--json") == 0) {
            want_json = 1;
            idx++;
        } else if (strcmp(argv[idx], "--port") == 0 && idx + 1 < argc) {
            port = atoi(argv[idx + 1]);
            port_explicit = 1;
            idx += 2;
        } else if (strcmp(argv[idx], "--attach") == 0) {
            is_attach = 1;
            idx++;
        } else {
            return fallback_to_python(argc, argv);
        }
    }

    if (idx >= argc) return fallback_to_python(argc, argv);

    char token[256] = "";
    read_auth_token(token, sizeof(token));
    if (!token[0]) return fallback_to_python(argc, argv);

    const char *cmd = argv[idx];
    int target_port = is_attach && !port_explicit ? DEFAULT_BRIDGE_PORT : port;

    /* Fast-path desktop UIA commands -> warm desktop daemon (19227) */
    if (strcmp(cmd, "app") == 0 && idx + 1 < argc) {
        const char *sub = argv[idx + 1];
        target_port = port_explicit ? port : DEFAULT_DESKTOP_PORT;
        StrBuf body;
        sb_init(&body);

        if (strcmp(sub, "windows") == 0 || strcmp(sub, "list") == 0) {
            sb_append(&body, "{\"op\":\"windows\",\"params\":{}}");
        } else if (strcmp(sub, "foreground") == 0) {
            sb_append(&body, "{\"op\":\"foreground_check\",\"params\":{\"snap_if_dialog\":true}}");
        } else if (strcmp(sub, "focus") == 0 && idx + 2 < argc) {
            sb_append(&body, "{\"op\":\"focus\",\"params\":{\"window\":");
            sb_append_json_str(&body, argv[idx + 2]);
            sb_append(&body, "}}");
        } else if (strcmp(sub, "close") == 0 && idx + 2 < argc) {
            sb_append(&body, "{\"op\":\"close\",\"params\":{\"window\":");
            sb_append_json_str(&body, argv[idx + 2]);
            sb_append(&body, "}}");
        } else if (strcmp(sub, "launch") == 0 && idx + 2 < argc) {
            sb_append(&body, "{\"op\":\"launch\",\"params\":{\"target\":");
            sb_append_json_str(&body, argv[idx + 2]);
            sb_append(&body, "}}");
        } else if (strcmp(sub, "installed") == 0) {
            const char *match = NULL;
            int limit = 40;
            for (int j = idx + 2; j < argc; ++j) {
                if (strcmp(argv[j], "--match") == 0 && j + 1 < argc) match = argv[++j];
                else if (strcmp(argv[j], "--limit") == 0 && j + 1 < argc) limit = atoi(argv[++j]);
                else { free(body.data); return fallback_to_python(argc, argv); }
            }
            sb_append(&body, "{\"op\":\"installed\",\"params\":{\"limit\":");
            char num[32]; snprintf(num, sizeof(num), "%d", limit); sb_append(&body, num);
            if (match) { sb_append(&body, ",\"match\":"); sb_append_json_str(&body, match); }
            sb_append(&body, "}}");
        } else if (strcmp(sub, "snap") == 0) {
            const char *win = "";
            int limit = 50;
            int diff = 0;
            for (int j = idx + 2; j < argc; ++j) {
                if (strcmp(argv[j], "--limit") == 0 && j + 1 < argc) limit = atoi(argv[++j]);
                else if (strcmp(argv[j], "--diff") == 0) diff = 1;
                else if (argv[j][0] != '-' && win[0] == '\0') win = argv[j];
                else { free(body.data); return fallback_to_python(argc, argv); }
            }
            sb_append(&body, "{\"op\":\"snap\",\"params\":{\"window\":");
            sb_append_json_str(&body, win);
            char num[64]; snprintf(num, sizeof(num), ",\"limit\":%d,\"diff\":%s}}", limit, diff ? "true" : "false");
            sb_append(&body, num);
        } else if (strcmp(sub, "keys") == 0 && idx + 2 < argc) {
            const char *keys = argv[idx + 2];
            const char *win = "";
            for (int j = idx + 3; j < argc; ++j) {
                if (strcmp(argv[j], "--window") == 0 && j + 1 < argc) win = argv[++j];
                else { free(body.data); return fallback_to_python(argc, argv); }
            }
            sb_append(&body, "{\"op\":\"keys\",\"params\":{\"keys\":");
            sb_append_json_str(&body, keys);
            sb_append(&body, ",\"window\":");
            sb_append_json_str(&body, win);
            sb_append(&body, "}}");
        } else if (strcmp(sub, "click") == 0 && idx + 2 < argc) {
            const char *target = argv[idx + 2];
            const char *win = "";
            int diff = 0, snap = 0;
            for (int j = idx + 3; j < argc; ++j) {
                if (strcmp(argv[j], "--window") == 0 && j + 1 < argc) win = argv[++j];
                else if (strcmp(argv[j], "--diff") == 0) diff = 1;
                else if (strcmp(argv[j], "--snap") == 0) snap = 1;
                else { free(body.data); return fallback_to_python(argc, argv); }
            }
            sb_append(&body, "{\"op\":\"click\",\"params\":{\"target\":");
            sb_append_json_str(&body, target);
            sb_append(&body, ",\"window\":");
            sb_append_json_str(&body, win);
            sb_append(&body, diff ? ",\"diff\":true" : ",\"diff\":false");
            sb_append(&body, snap ? ",\"snap\":true}}" : ",\"snap\":false}}");
        } else {
            free(body.data);
            return fallback_to_python(argc, argv);
        }

        int rc = post_local_daemon(target_port, body.data, want_json, token);
        free(body.data);
        if (rc == -1) return fallback_to_python(argc, argv);
        return rc;
    }

    /* Fast-path warm browser daemon commands */
    StrBuf body;
    sb_init(&body);
    if (strcmp(cmd, "tabs") == 0 && idx + 1 == argc) {
        sb_append(&body, "{\"op\":\"tabs\",\"params\":{}}");
    } else if (strcmp(cmd, "url") == 0 && idx + 1 == argc) {
        sb_append(&body, "{\"op\":\"url\",\"params\":{}}");
    } else if (strcmp(cmd, "ping") == 0 && idx + 1 == argc) {
        sb_append(&body, "{\"op\":\"ping\",\"params\":{}}");
    } else if (strcmp(cmd, "open") == 0 && idx + 2 == argc) {
        sb_append(&body, "{\"op\":\"open\",\"params\":{\"url\":");
        sb_append_json_str(&body, argv[idx + 1]);
        sb_append(&body, "}}");
    } else if (strcmp(cmd, "newtab") == 0 && idx + 2 == argc) {
        sb_append(&body, "{\"op\":\"newtab\",\"params\":{\"url\":");
        sb_append_json_str(&body, argv[idx + 1]);
        sb_append(&body, "}}");
    } else if (strcmp(cmd, "snap") == 0) {
        int limit = 50, vp = 0, all = 0, diff = 0, since = -1;
        const char *detail = "summary";
        const char *only = NULL;
        for (int j = idx + 1; j < argc; ++j) {
            if (strcmp(argv[j], "--limit") == 0 && j + 1 < argc) limit = atoi(argv[++j]);
            else if (strcmp(argv[j], "--viewport-only") == 0) vp = 1;
            else if (strcmp(argv[j], "--all") == 0) all = 1;
            else if (strcmp(argv[j], "--diff") == 0) diff = 1;
            else if (strcmp(argv[j], "--since") == 0 && j + 1 < argc) since = atoi(argv[++j]);
            else if (strcmp(argv[j], "--detail") == 0 && j + 1 < argc) detail = argv[++j];
            else if (strcmp(argv[j], "--only") == 0 && j + 1 < argc) only = argv[++j];
            else { free(body.data); return fallback_to_python(argc, argv); }
        }
        sb_append(&body, "{\"op\":\"snap\",\"params\":{\"detail\":");
        sb_append_json_str(&body, detail);
        char num[128];
        snprintf(num, sizeof(num), ",\"limit\":%d,\"viewport_only\":%s,\"all\":%s,\"diff\":%s",
            limit, vp ? "true" : "false", all ? "true" : "false", diff ? "true" : "false");
        sb_append(&body, num);
        if (since >= 0) { snprintf(num, sizeof(num), ",\"since\":%d", since); sb_append(&body, num); }
        if (only) { sb_append(&body, ",\"only\":"); sb_append_json_str(&body, only); }
        sb_append(&body, "}}");
    } else if (strcmp(cmd, "click") == 0 && idx + 2 == argc) {
        sb_append(&body, "{\"op\":\"click\",\"params\":{\"target\":");
        sb_append_json_str(&body, argv[idx + 1]);
        sb_append(&body, "}}");
    } else if (strcmp(cmd, "fill") == 0 && idx + 3 <= argc) {
        int submit = 0, settle = 0;
        for (int j = idx + 3; j < argc; ++j) {
            if (strcmp(argv[j], "--submit") == 0) submit = 1;
            else if (strcmp(argv[j], "--settle") == 0) settle = 1;
            else { free(body.data); return fallback_to_python(argc, argv); }
        }
        sb_append(&body, "{\"op\":\"fill\",\"params\":{\"target\":");
        sb_append_json_str(&body, argv[idx + 1]);
        sb_append(&body, ",\"text\":");
        sb_append_json_str(&body, argv[idx + 2]);
        sb_append(&body, submit ? ",\"submit\":true" : ",\"submit\":false");
        sb_append(&body, settle ? ",\"settle\":true}}" : ",\"settle\":false}}");
    } else if (strcmp(cmd, "form-fill") == 0 && idx + 2 <= argc) {
        int submit = 0, allow_sens = 0;
        for (int j = idx + 2; j < argc; ++j) {
            if (strcmp(argv[j], "--submit") == 0) submit = 1;
            else if (strcmp(argv[j], "--allow-sensitive") == 0) allow_sens = 1;
            else { free(body.data); return fallback_to_python(argc, argv); }
        }
        sb_append(&body, "{\"op\":\"form_fill\",\"params\":{\"values\":");
        sb_append_json_str(&body, argv[idx + 1]);
        sb_append(&body, submit ? ",\"submit\":true" : ",\"submit\":false");
        sb_append(&body, allow_sens ? ",\"allow_sensitive\":true}}" : ",\"allow_sensitive\":false}}");
    } else if (strcmp(cmd, "eval") == 0 && idx + 2 == argc) {
        sb_append(&body, "{\"op\":\"eval\",\"params\":{\"js\":");
        sb_append_json_str(&body, argv[idx + 1]);
        sb_append(&body, "}}");
    } else if (strcmp(cmd, "grep") == 0 && idx + 2 <= argc) {
        int max_m = 20;
        for (int j = idx + 2; j < argc; ++j) {
            if (strcmp(argv[j], "--max-matches") == 0 && j + 1 < argc) max_m = atoi(argv[++j]);
            else { free(body.data); return fallback_to_python(argc, argv); }
        }
        sb_append(&body, "{\"op\":\"grep\",\"params\":{\"pattern\":");
        sb_append_json_str(&body, argv[idx + 1]);
        char num[64]; snprintf(num, sizeof(num), ",\"max_matches\":%d}}", max_m);
        sb_append(&body, num);
    } else {
        free(body.data);
        return fallback_to_python(argc, argv);
    }

    int rc = post_local_daemon(target_port, body.data, want_json, token);
    free(body.data);
    if (rc == -1) return fallback_to_python(argc, argv);
    return rc;
}
