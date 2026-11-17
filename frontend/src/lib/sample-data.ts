export type SalesRecord = {
  order_id: string;
  date: string;
  region: string;
  category: string;
  revenue: number;
  quantity: number;
};

const regions = ["Northeast", "Southeast", "Midwest", "West"];
const categories = ["Technology", "Home", "Apparel", "Beauty", "Outdoor"];

/** Deterministic, synthetic records for the Phase 1 local workspace demo. */
export const sampleSalesData: SalesRecord[] = Array.from({ length: 120 }, (_, index) => {
  const month = index % 12;
  const day = (index * 7) % 28 + 1;
  return {
    order_id: `AA-${String(10421 + index).padStart(6, "0")}`,
    date: `2025-${String(month + 1).padStart(2, "0")}-${String(day).padStart(2, "0")}`,
    region: regions[(index * 3 + Math.floor(index / 5)) % regions.length],
    category: categories[(index * 2 + Math.floor(index / 7)) % categories.length],
    revenue: Number((42.5 + ((index * 137) % 1840) + (index % 4) * 18.75).toFixed(2)),
    quantity: (index * 5) % 14 + 1,
  };
});

export const sampleDatasetName = "northstar_sales_sample.csv";
