import Foundation

/// Склонение существительных после числа: «1 запись», «2 записи», «5 записей», «21 запись».
public enum RussianPlural {
    public static func form(_ count: Int, one: String, few: String, many: String) -> String {
        let value = abs(count)
        if (11...14).contains(value % 100) { return many }
        switch value % 10 {
        case 1: return one
        case 2...4: return few
        default: return many
        }
    }

    public static func recordings(_ count: Int) -> String {
        "\(count) " + form(count, one: "запись", few: "записи", many: "записей")
    }
}
