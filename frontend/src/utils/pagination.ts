import {PaginatedResponse} from "../models/PaginatedResponse";

/** Page number of a DRF `next` link, or null when there is no next page. */
export function getNextPageNumber(next: string | null | undefined, currentPage: number): number | null {
    if (!next) return null;
    const match = /[?&]page=(\d+)/.exec(next);
    const page = match ? parseInt(match[1], 10) : currentPage + 1;
    // A link that does not move forward would loop forever.
    return page > currentPage ? page : null;
}

/**
 * Loads every page of a page-numbered list. `fetchPage` gets the 1-based page
 * number. An endpoint that answers with a plain array is returned as is.
 */
export async function collectAllPages<T>(
    fetchPage: (page: number) => Promise<PaginatedResponse<T> | T[]>,
    maxPages: number = 200
): Promise<T[]> {
    let results: T[] = [];
    let page: number | null = 1;
    let fetched = 0;

    while (page !== null && fetched < maxPages) {
        const data: PaginatedResponse<T> | T[] = await fetchPage(page);
        fetched += 1;
        if (Array.isArray(data)) {
            return results.concat(data);
        }
        results = results.concat(data?.results ?? []);
        page = getNextPageNumber(data?.next, page);
    }
    return results;
}
