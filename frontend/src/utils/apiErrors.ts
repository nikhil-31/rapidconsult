export type FieldErrors = Record<string, string[]>;

export interface ParsedApiError {
    status: number | null;
    /** Field name (nested serializers as `parent.child`) to its messages. */
    fieldErrors: FieldErrors;
    /** `detail` / `non_field_errors` messages, not tied to a field. */
    general: string[];
}

const NON_FIELD_KEYS = ["detail", "non_field_errors"];

function toMessages(value: unknown): string[] {
    if (value === null || value === undefined) return [];
    if (Array.isArray(value)) {
        return value.reduce<string[]>((acc, item) => acc.concat(toMessages(item)), []);
    }
    if (typeof value === "object") {
        return Object.values(value as Record<string, unknown>).reduce<string[]>(
            (acc, item) => acc.concat(toMessages(item)),
            []
        );
    }
    return [String(value)];
}

function collect(data: Record<string, unknown>, prefix: string, parsed: ParsedApiError) {
    Object.entries(data).forEach(([key, value]) => {
        if (!prefix && NON_FIELD_KEYS.includes(key)) {
            parsed.general.push(...toMessages(value));
            return;
        }
        const name = prefix ? `${prefix}.${key}` : key;
        if (value && typeof value === "object" && !Array.isArray(value)) {
            collect(value as Record<string, unknown>, name, parsed);
            return;
        }
        const messages = toMessages(value);
        if (messages.length > 0) {
            parsed.fieldErrors[name] = messages;
        }
    });
}

/** Normalises a DRF error response (axios error) into field and general messages. */
export function parseApiError(error: unknown): ParsedApiError {
    const response = (error as any)?.response;
    const parsed: ParsedApiError = {
        status: typeof response?.status === "number" ? response.status : null,
        fieldErrors: {},
        general: [],
    };
    const data = response?.data;
    if (Array.isArray(data)) {
        parsed.general.push(...toMessages(data));
    } else if (data && typeof data === "object") {
        collect(data as Record<string, unknown>, "", parsed);
    } else if (typeof data === "string" && data.length > 0 && data.length < 300 && data.indexOf("<") === -1) {
        parsed.general.push(data);
    }
    return parsed;
}

/**
 * Splits field errors into the ones a form can show next to an input and the
 * rest. `fieldMap` renames API fields to form fields (`org_profile.role` -> `role`).
 */
export function toFormFieldErrors(
    fieldErrors: FieldErrors,
    formFields: string[],
    fieldMap: Record<string, string> = {}
): { fields: { name: string; errors: string[] }[]; unmatched: string[] } {
    const fields: { name: string; errors: string[] }[] = [];
    const unmatched: string[] = [];
    Object.entries(fieldErrors).forEach(([apiName, errors]) => {
        const name = fieldMap[apiName] ?? apiName;
        if (formFields.includes(name)) {
            fields.push({name, errors});
        } else {
            unmatched.push(`${apiName}: ${errors.join(" ")}`);
        }
    });
    return {fields, unmatched};
}

/** One line for a toast: permission problems first, then whatever the API said. */
export function getApiErrorMessage(
    error: unknown,
    fallback: string,
    forbiddenMessage: string = "You do not have permission to do this."
): string {
    const parsed = parseApiError(error);
    if (parsed.status === 403) {
        return forbiddenMessage;
    }
    if (parsed.general.length > 0) {
        return parsed.general.join(" ");
    }
    const firstField = Object.keys(parsed.fieldErrors)[0];
    if (firstField) {
        return `${firstField}: ${parsed.fieldErrors[firstField].join(" ")}`;
    }
    return fallback;
}
