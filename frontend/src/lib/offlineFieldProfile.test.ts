// @vitest-environment jsdom
import { afterEach, describe, expect, it } from "vitest";

import { clearFieldProfile, loadFieldProfile, saveFieldProfile } from "./offlineFieldProfile";

const profile = {
  workspace_code: "demo",
  user_account_id: "user-1",
  display_name: "Test",
  timezone: "Africa/Conakry",
  sites: [{ site_id: "site-1", code: "S1", name: "Site fictif", timezone: null }],
};

afterEach(() => localStorage.clear());

describe("profil terrain hors ligne", () => {
  it("ne conserve pas les champs supplémentaires", () => {
    const extended = { ...profile, access_token: "fake-test-only", sites: profile.sites.map((site) => ({ ...site, extra: "discard" })) };
    saveFieldProfile(extended);
    expect(loadFieldProfile()).toEqual(profile);
    expect(localStorage.getItem("minefleet-field-profile-v1")).not.toContain("fake-test-only");
    expect(localStorage.getItem("minefleet-field-profile-v1")).not.toContain("discard");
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
