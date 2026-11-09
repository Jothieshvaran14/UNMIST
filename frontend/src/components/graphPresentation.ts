/**
 * Presentation helpers shared by the knowledge graph and the overview.
 *
 * Kept free of Cytoscape imports so pages that only need to label a
 * relationship or mastery state do not pull the graph engine into their
 * bundle.
 */

export const EDGE_COLORS: Record<string, string> = {
  prerequisite_of: "#7fb4d9",
  part_of: "#5fb68a",
  related_to: "#8b9d92",
  implements: "#e0b25c",
  extends: "#a4c99b",
  contrasts_with: "#e8838d",
  example_of: "#c7e0be",
  applies_to: "#8fd0ae",
};

/** Render a stored snake_case relationship/state value for humans. */
export function humanizeRelationship(value: string): string {
  return value.replace(/_/g, " ");
}

export function humanizeState(value: string): string {
  return value.replace(/_/g, " ");
}
