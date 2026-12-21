// @vitest-environment jsdom
import { afterEach, describe, expect, it } from "vitest";

import { FIELD_PROFILE_MAX_AGE_MS, clearFieldProfile, loadFieldProfile, saveFieldProfile } from "./offlineFieldProfile";

const profile = {
  workspace_code: "demo",
  user_account_id: "user-1",
  display_name: "Test",
  timezone: "Africa/Conakry",
  sites: [{ site_id: "site-1", code: "S1", name: "Site fictif", timezone: null }],
};

afterEach(() => localStorage.clear());

describe("profil terrain hors ligne", () => {
  it("expire 7 jours après la dernière session en ligne et s'efface (tablette partagée, P13-13)", () => {
    const t0 = Date.parse("2026-12-21T08:00:00Z");
    saveFieldProfile(profile, t0);
    expect(loadFieldProfile(t0 + FIELD_PROFILE_MAX_AGE_MS)).toEqual(profile);
    expect(loadFieldProfile(t0 + FIELD_PROFILE_MAX_AGE_MS + 1)).toBeNull();
    expect(localStorage.getItem("minefleet-field-profile-v1")).toBeNull();
  });

  it("une nouvelle session en ligne relance le délai ; une date future est refusée", () => {
    const t0 = Date.parse("2026-12-21T08:00:00Z");
    saveFieldProfile(profile, t0);
    saveFieldProfile(profile, t0 + 6 * 24 * 3600 * 1000);
    expect(loadFieldProfile(t0 + FIELD_PROFILE_MAX_AGE_MS + 1)).toEqual(profile);
    saveFieldProfile(profile, t0 + 1000);
    expect(loadFieldProfile(t0)).toBeNull();
  });

  it("un profil sans date (antérieur) est daté à la lecture et expire au plus tard 7 jours après", () => {
    const t0 = Date.parse("2026-12-21T08:00:00Z");
    localStorage.setItem("minefleet-field-profile-v1", JSON.stringify(profile));
    expect(loadFieldProfile(t0)).toEqual(profile);
    expect(loadFieldProfile(t0 + FIELD_PROFILE_MAX_AGE_MS + 1)).toBeNull();
  });

  it("ne conserve pas les champs supplémentaires", () => {
    const extended = { ...profile, access_token: "fake-test-only", sites: profile.sites.map((site) => ({ ...site, extra: "discard" })) };
    saveFieldProfile(extended);
    expect(loadFieldProfile()).toEqual(profile);
    expect(localStorage.getItem("minefleet-field-profile-v1")).not.toContain("fake-test-only");
    expect(localStorage.getItem("minefleet-field-profile-v1")).not.toContain("discard");
  });

  it("nettoie les anciens profils contenant des champs supplémentaires", () => {
    localStorage.setItem("minefleet-field-profile-v1", JSON.stringify({ ...profile, extra: "legacy", sites: profile.sites.map((site) => ({ ...site, extra: "legacy" })) }));
    expect(loadFieldProfile()).toEqual(profile);
    expect(localStorage.getItem("minefleet-field-profile-v1")).not.toContain("legacy");
  });

  it("refuse un site malformé", () => {
    localStorage.setItem("minefleet-field-profile-v1", JSON.stringify({ ...profile, sites: [null] }));
    expect(loadFieldProfile()).toBeNull();
  });

  it("supprime le profil sans site autorisé", () => {
    saveFieldProfile(profile);
    saveFieldProfile({ ...profile, sites: [] });
    expect(loadFieldProfile()).toBeNull();
    saveFieldProfile(profile);
    clearFieldProfile();
    expect(loadFieldProfile()).toBeNull();
  });
});
