import {getApiErrorMessage, parseApiError, toFormFieldErrors} from "./apiErrors";

const axiosError = (status: number, data: unknown) => ({response: {status, data}});

describe("parseApiError", () => {
    test("splits DRF field errors from detail and non_field_errors", () => {
        const parsed = parseApiError(axiosError(400, {
            password: ["This password is too short.", "This password is too common."],
            email: "Enter a valid email address.",
            non_field_errors: ["Something else."],
        }));
        expect(parsed.status).toBe(400);
        expect(parsed.fieldErrors).toEqual({
            password: ["This password is too short.", "This password is too common."],
            email: ["Enter a valid email address."],
        });
        expect(parsed.general).toEqual(["Something else."]);
    });

    test("flattens nested serializer errors with dotted names", () => {
        const parsed = parseApiError(axiosError(400, {org_profile: {role: ["This field is required."]}}));
        expect(parsed.fieldErrors).toEqual({"org_profile.role": ["This field is required."]});
    });

    test("a 403 detail is a general message", () => {
        const parsed = parseApiError(axiosError(403, {detail: "Only organization admins can perform this action."}));
        expect(parsed.status).toBe(403);
        expect(parsed.general).toEqual(["Only organization admins can perform this action."]);
        expect(parsed.fieldErrors).toEqual({});
    });

    test("network errors and HTML error pages carry no messages", () => {
        expect(parseApiError(new Error("Network Error"))).toEqual({status: null, fieldErrors: {}, general: []});
        expect(parseApiError(axiosError(500, "<html>Server Error</html>")).general).toEqual([]);
    });
});

describe("toFormFieldErrors", () => {
    test("maps API fields onto form fields and reports the rest", () => {
        const {fields, unmatched} = toFormFieldErrors(
            {
                password: ["Too short."],
                "org_profile.role": ["Required."],
                profile_picture: ["Upload a valid image."],
            },
            ["password", "role"],
            {"org_profile.role": "role"},
        );
        expect(fields).toEqual([
            {name: "password", errors: ["Too short."]},
            {name: "role", errors: ["Required."]},
        ]);
        expect(unmatched).toEqual(["profile_picture: Upload a valid image."]);
    });
});

describe("getApiErrorMessage", () => {
    test("403 uses the permission message", () => {
        expect(getApiErrorMessage(axiosError(403, {detail: "x"}), "fallback", "Admins only.")).toBe("Admins only.");
    });

    test("otherwise prefers the API detail, then a field error, then the fallback", () => {
        expect(getApiErrorMessage(axiosError(400, {detail: "Bad input."}), "fallback")).toBe("Bad input.");
        expect(getApiErrorMessage(axiosError(400, {name: ["Required."]}), "fallback")).toBe("name: Required.");
        expect(getApiErrorMessage(new Error("Network Error"), "fallback")).toBe("fallback");
    });
});
