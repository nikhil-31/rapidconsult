import api from "./axios";
import endpoints from "./endpoints";
import {
    buildConsultationStatusPayload,
    deleteDepartment,
    deleteLocation,
    deleteUnit,
    getConsultationsByStatus,
    removeUserFromOrganization,
    updateConsultationStatus,
} from "./services";

// CRA resets mocks before each test, so return values are set in beforeEach.
jest.mock("./axios", () => ({
    __esModule: true,
    default: {
        get: jest.fn(),
        post: jest.fn(),
        put: jest.fn(),
        patch: jest.fn(),
        delete: jest.fn(),
    },
    setUnauthorizedHandler: jest.fn(),
}));

const mockedApi = api as jest.Mocked<typeof api>;

beforeEach(() => {
    mockedApi.patch.mockResolvedValue({data: {}});
    mockedApi.delete.mockResolvedValue({data: null});
});

describe("buildConsultationStatusPayload", () => {
    const now = new Date("2026-01-02T03:04:05.000Z");

    test.each(["closed", "completed"] as const)("sets closed_at when the status is %s", (status) => {
        const payload = buildConsultationStatusPayload(status, "remarks", "review", 1, 2, now);
        expect(payload).toEqual({
            status,
            consultant_remarks: "remarks",
            consultant_review: "review",
            organization_id: 1,
            location_id: 2,
            closed_at: "2026-01-02T03:04:05.000Z",
        });
    });

    test.each(["pending", "in_progress"] as const)("does not set closed_at when the status is %s", (status) => {
        const payload = buildConsultationStatusPayload(status, "remarks", "review", 1, 2, now);
        expect(payload).not.toHaveProperty("closed_at");
        expect(payload.status).toBe(status);
    });
});

describe("updateConsultationStatus", () => {
    test("an in-progress update is sent without closed_at", async () => {
        await updateConsultationStatus(5, "in_progress", "r", "v", 1, 2);
        expect(mockedApi.patch).toHaveBeenCalledTimes(1);
        const [url, payload] = mockedApi.patch.mock.calls[0];
        expect(url).toBe(`${endpoints.consultations}5/`);
        expect(payload).not.toHaveProperty("closed_at");
    });

    test("closing sends closed_at", async () => {
        await updateConsultationStatus(5, "closed", "r", "v", 1, 2);
        const payload = mockedApi.patch.mock.calls[0][1] as { closed_at?: string };
        expect(typeof payload.closed_at).toBe("string");
    });
});

describe("getConsultationsByStatus", () => {
    test("loads every page, keeping the filters on each request", async () => {
        mockedApi.get.mockImplementation(async (_url: string, config?: any) => {
            const page = config?.params?.page ?? 1;
            return page === 1
                ? {data: {count: 3, next: "http://localhost:8000/api/consultations/?page=2", previous: null, results: [{id: 1}, {id: 2}]}}
                : {data: {count: 3, next: null, previous: null, results: [{id: 3}]}};
        });

        const consultations = await getConsultationsByStatus("pending", "7", "9");

        expect(consultations.map((c) => c.id)).toEqual([1, 2, 3]);
        expect(mockedApi.get).toHaveBeenCalledTimes(2);
        expect(mockedApi.get).toHaveBeenNthCalledWith(1, endpoints.consultations, {
            params: {status: "pending", organization_id: "7", location_id: "9"},
        });
        expect(mockedApi.get).toHaveBeenNthCalledWith(2, endpoints.consultations, {
            params: {status: "pending", organization_id: "7", location_id: "9", page: 2},
        });
    });
});

describe("admin deletes", () => {
    test("each delete calls its own detail endpoint", async () => {
        await deleteLocation(3);
        await deleteDepartment(4);
        await deleteUnit(5);
        await removeUserFromOrganization(6);

        expect(mockedApi.delete.mock.calls.map((call) => call[0])).toEqual([
            "locations/3/",
            "departments/4/",
            "units/5/",
            "allowed-location/6/",
        ]);
    });
});
