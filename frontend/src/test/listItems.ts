/** List items for the page tests, with the invented names of the backend's test catalog. */
import type { ActorItem, ActorRole, CharacterItem, TitleItem } from "../api/types";

export function titleItem(overrides: Partial<TitleItem> = {}): TitleItem {
  return {
    ref: "title:movie:1",
    kind: "movie",
    name: "Copper Falcon",
    season: null,
    release_date: "2008-05-02",
    upcoming: false,
    phase: 1,
    continuity: "MCU",
    is_mcu: true,
    cover_url: "https://images.test/copper-falcon.jpg",
    lead_image_url: null,
    ...overrides,
  };
}

export function characterItem(overrides: Partial<CharacterItem> = {}): CharacterItem {
  return {
    ref: "character:1",
    name: "Mira Vale",
    alias: "Copper Falcon",
    continuity: "MCU",
    is_mcu: true,
    image_url: "https://images.test/mira-vale.jpg",
    actors: ["Rowan Pike", "Ellis Thorne"],
    variant: null,
    ...overrides,
  };
}

export function actorRole(overrides: Partial<ActorRole> = {}): ActorRole {
  return {
    ref: "character:4",
    name: "Old Rival",
    continuity: "MCU",
    is_mcu: true,
    recast: false,
    variant: null,
    ...overrides,
  };
}

export function actorItem(overrides: Partial<ActorItem> = {}): ActorItem {
  return { name: "Jordan Vance", characters: [actorRole()], title_count: 1, ...overrides };
}
