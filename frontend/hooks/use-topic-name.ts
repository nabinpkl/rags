"use client";

import { useQuery } from "@tanstack/react-query";

import { fetchCatalogFacets } from "@/lib/api-client";

/** The name of an arXiv category code, or the code itself while the name is
 * unknown. Same key as the RAG demo's list at rest, which has usually fetched
 * it already. */
export function useTopicName(code: string): string {
  const { data } = useQuery({
    queryKey: ["catalog-facets", undefined, undefined, undefined, "indexed"],
    queryFn: () => fetchCatalogFacets({ holding: "indexed" }),
  });
  return data?.categories.find((topic) => topic.value === code)?.name ?? code;
}
