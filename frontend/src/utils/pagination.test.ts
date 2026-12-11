import {collectAllPages, getNextPageNumber} from "./pagination";
import {PaginatedResponse} from "../models/PaginatedResponse";

const pageOf = <T, >(results: T[], next: string | null): PaginatedResponse<T> => ({
    count: 0,
    next,
    previous: null,
    results,
});

describe("getNextPageNumber", () => {
    test("reads the page number from a DRF next link", () => {
        expect(getNextPageNumber("http://api.test/api/consultations/?page=2&status=pending", 1)).toBe(2);
        expect(getNextPageNumber("http://api.test/api/consultations/?status=pending&page=7", 6)).toBe(7);
    });

    test("no next link means no next page", () => {
        expect(getNextPageNumber(null, 1)).toBeNull();
        expect(getNextPageNumber(undefined, 1)).toBeNull();
        expect(getNextPageNumber("", 1)).toBeNull();
    });

    test("falls back to the following page when the link has no page parameter", () => {
        expect(getNextPageNumber("http://api.test/api/consultations/?cursor=abc", 3)).toBe(4);
        // page_size must not be mistaken for page
        expect(getNextPageNumber("http://api.test/api/consultations/?page_size=5", 3)).toBe(4);
    });

    test("a link that does not move forward stops the loop", () => {
        expect(getNextPageNumber("http://api.test/api/consultations/?page=2", 2)).toBeNull();
    });
});

describe("collectAllPages", () => {
    test("follows next links and concatenates every page in order", async () => {
        const pages: Record<number, PaginatedResponse<number>> = {
            1: pageOf([1, 2], "http://api.test/x/?page=2"),
            2: pageOf([3, 4], "http://api.test/x/?page=3"),
            3: pageOf([5], null),
        };
        const requested: number[] = [];

        const all = await collectAllPages<number>(async (page) => {
            requested.push(page);
            return pages[page];
        });

        expect(all).toEqual([1, 2, 3, 4, 5]);
        expect(requested).toEqual([1, 2, 3]);
    });

    test("a single page is requested once", async () => {
        const requested: number[] = [];
        const all = await collectAllPages<string>(async (page) => {
            requested.push(page);
            return pageOf(["a"], null);
        });
        expect(all).toEqual(["a"]);
        expect(requested).toEqual([1]);
    });

    test("an unpaginated array response is returned as is", async () => {
        expect(await collectAllPages<number>(async () => [1, 2, 3])).toEqual([1, 2, 3]);
    });

    test("stops at maxPages even if the API keeps returning a next link", async () => {
        const requested: number[] = [];
        const all = await collectAllPages<number>(async (page) => {
            requested.push(page);
            return pageOf([page], `http://api.test/x/?page=${page + 1}`);
        }, 3);
        expect(all).toEqual([1, 2, 3]);
        expect(requested).toEqual([1, 2, 3]);
    });

    test("a failing page rejects instead of returning partial data", async () => {
        await expect(
            collectAllPages<number>(async (page) => {
                if (page === 2) throw new Error("boom");
                return pageOf([1], "http://api.test/x/?page=2");
            })
        ).rejects.toThrow("boom");
    });
});
