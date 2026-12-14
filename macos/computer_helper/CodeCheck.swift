import Foundation
import Security

// Code-signature questions about processes, asked of the running image (a strict dynamic check),
// never of the file at the process's path: a file can be swapped between the check and the use.

@_silgen_name("responsibility_get_pid_responsible_for_pid")
func responsiblePid(_ pid: pid_t) -> pid_t

enum CodeCheck {
    static func teamRequirement(_ team: String) -> String {
        "anchor apple generic and certificate leaf[subject.OU] = \"\(team)\""
    }

    static func cdhashRequirement(_ hash: String) -> String { "cdhash H\"\(hash)\"" }

    private static func hex(_ data: Data) -> String { data.map { String(format: "%02x", $0) }.joined() }

    static func guest(_ pid: Int32) -> SecCode? {
        var code: SecCode?
        let attrs = [kSecGuestAttributePid as String: Int(pid)] as CFDictionary
        guard SecCodeCopyGuestWithAttributes(nil, attrs, SecCSFlags(rawValue: 0), &code) == errSecSuccess else { return nil }
        return code
    }

    private static func requirement(_ text: String) -> SecRequirement? {
        var req: SecRequirement?
        guard SecRequirementCreateWithString(text as CFString, SecCSFlags(rawValue: 0), &req) == errSecSuccess else { return nil }
        return req
    }

    /// Strict dynamic validation of the running process against a requirement. Any error is a "no".
    static func dynamicPasses(pid: Int32, requirement text: String) -> Bool {
        guard let code = guest(pid), let req = requirement(text) else { return false }
        var err: Unmanaged<CFError>?
        let status = SecCodeCheckValidityWithErrors(code, SecCSFlags(rawValue: kSecCSStrictValidate), req, &err)
        err?.release()
        return status == errSecSuccess
    }

    /// Static validation of a file, for the check made before it is started.
    static func staticPasses(path: String, requirement text: String) -> Bool {
        var sc: SecStaticCode?
        guard SecStaticCodeCreateWithPath(URL(fileURLWithPath: path) as CFURL, SecCSFlags(rawValue: 0), &sc) == errSecSuccess,
              let code = sc, let req = requirement(text) else { return false }
        var err: Unmanaged<CFError>?
        let status = SecStaticCodeCheckValidityWithErrors(code, SecCSFlags(rawValue: kSecCSStrictValidate), req, &err)
        err?.release()
        return status == errSecSuccess
    }

    /// The cdhash of the image a process is running.
    static func runningCDHash(pid: Int32) -> String? {
        guard let code = guest(pid) else { return nil }
        var info: CFDictionary?
        guard SecCodeCopySigningInformation(unsafeBitCast(code, to: SecStaticCode.self),
                                            SecCSFlags(rawValue: kSecCSDynamicInformation), &info) == errSecSuccess,
              let dict = info as? [String: Any], let unique = dict[kSecCodeInfoUnique as String] as? Data else { return nil }
        return hex(unique)
    }

    /// The cdhash of a file on disk (tests pin it; the product takes the hash from running clients).
    static func fileCDHash(path: String) -> String? {
        var sc: SecStaticCode?
        guard SecStaticCodeCreateWithPath(URL(fileURLWithPath: path) as CFURL, SecCSFlags(rawValue: 0), &sc) == errSecSuccess,
              let code = sc else { return nil }
        var info: CFDictionary?
        guard SecCodeCopySigningInformation(code, SecCSFlags(rawValue: kSecCSSigningInformation), &info) == errSecSuccess,
              let dict = info as? [String: Any], let unique = dict[kSecCodeInfoUnique as String] as? Data else { return nil }
        return hex(unique)
    }
}
