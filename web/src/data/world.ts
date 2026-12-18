// Parts of the world one can look at on Expansion; the countries themselves come from the server (data/europe.ts).
export type Region = 'world' | 'europe' | 'north_america' | 'south_america' | 'asia_pacific' | 'middle_east'
export const REGIONS: { id: Region; name: string; bounds: [number, number][] }[] = [
  { id: 'world', name: 'World', bounds: [[-36, -122], [60, 150]] },
  // The view the Expansion tab always had.
  { id: 'europe', name: 'Europe', bounds: [[42, -2], [58, 22]] },
  { id: 'north_america', name: 'North America', bounds: [[19, -123], [50, -71]] },
  { id: 'south_america', name: 'South America', bounds: [[-26, -50], [-19, -40]] },
  { id: 'asia_pacific', name: 'Asia-Pacific', bounds: [[-36, 75], [40, 150]] },
  { id: 'middle_east', name: 'Middle East', bounds: [[22, 50], [27, 58]] },
]

const CODES: Partial<Record<Region, string[]>> = {
  north_america: ['US', 'CA', 'MX'],
  south_america: ['BR'],
  asia_pacific: ['SG', 'AU', 'JP', 'HK', 'KR', 'IN', 'TH', 'VN', 'ID', 'CN'],
  middle_east: ['AE'],
}
export const regionOf = (code: string): Region => (Object.keys(CODES) as Region[]).find((r) => CODES[r]!.includes(code)) ?? 'europe'
export const inRegion = (code: string, r: Region) => r === 'world' || regionOf(code) === r
