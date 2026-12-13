import { expect, test } from "@playwright/test";

const MOCK_URL = process.env.E2E_MOCK_URL ?? "http://127.0.0.1:8010";

test.describe("Sutra End-to-End Journeys (E2E-01 to E2E-05)", () => {
  test("E2E-01: Hero FinBank Hinglish + Barge-In + Spoken Haan + Brief Viewer", async ({
    page,
    request,
  }) => {
    const resetResp = await request.post(`${MOCK_URL}/inspection/reset`);
    expect(resetResp.ok()).toBeTruthy();

    await page.goto("/voice");
    await expect(page.getByTestId("connection-status").getByText("Connected", { exact: true })).toBeVisible({
      timeout: 15000,
    });

    // Turn 1: Ask MD5/TLS, then barge in mid-stream with scram-sha-256
    await page
      .getByTestId("utterance-input")
      .fill("PG 16 md5_tls rotation chalega?");
    await page.getByTestId("send-utterance-btn").click();
    await expect(page.getByTestId("voice-transcript")).toContainText("md5_tls");

    await page.getByTestId("barge-in-btn").click();
    await page
      .getByTestId("utterance-input")
      .fill("Ruko—auth scram-sha-256 hai!");
    await page.getByTestId("send-utterance-btn").click();

    await expect(page.getByTestId("voice-transcript")).toContainText("v3.9");
    await expect(page.getByTestId("voice-transcript")).toContainText("v3.8");

    // Role-safe proof: Jira PAM-4821 present, raw scram.go strictly absent
    const proofText = await page
      .getByTestId("proof-pill")
      .last()
      .innerText();
    expect(proofText).toContain("PAM-4821");
    expect(proofText).not.toContain("scram.go");

    // Confirmation card renders -> tap Haan
    await expect(page.getByTestId("confirmation-card")).toBeVisible();
    await page.getByTestId("confirm-haan").click();

    const briefLink = page.getByTestId("generated-brief-link");
    await expect(briefLink).toBeVisible({ timeout: 10000 });
    await briefLink.click();

    await expect(page.getByTestId("verified-brief-card")).toBeVisible({
      timeout: 15000,
    });
    const briefCardText = await page
      .getByTestId("verified-brief-card")
      .innerText();
    expect(briefCardText).toContain("PostgreSQL 16");
    expect(briefCardText).not.toContain("scram.go");

    // Verify mock-services recorded 1 brief and 1 staged pack
    const stateResp = await request.get(`${MOCK_URL}/inspection/state`);
    const state = await stateResp.json();
    expect(state.sent_briefs_count).toBe(1);
    expect(state.staged_packs_count).toBe(1);
  });

  test("E2E-02: Spoken Denial / Nahi executes zero external mutations", async ({
    page,
    request,
  }) => {
    await request.post(`${MOCK_URL}/inspection/reset`);

    await page.goto("/voice");
    await expect(page.getByTestId("connection-status").getByText("Connected", { exact: true })).toBeVisible({
      timeout: 15000,
    });

    await page
      .getByTestId("utterance-input")
      .fill("PG 16 scram-sha-256 chalega?");
    await page.getByTestId("send-utterance-btn").click();
    await expect(page.getByTestId("confirmation-card")).toBeVisible();

    await page.getByTestId("confirm-nahi").click();
    await expect(page.getByTestId("voice-transcript")).toContainText(
      /Cancelled. Nothing changed/i
    );

    const state = await (await request.get(`${MOCK_URL}/inspection/state`)).json();
    expect(state.sent_briefs_count).toBe(0);
    expect(state.staged_packs_count).toBe(0);
  });

  test("E2E-03: Unverified Edge Case -> CODEOWNERS RFE + 2-Way Learn Loop", async ({
    page,
    request,
  }) => {
    await request.post(`${MOCK_URL}/inspection/reset`);

    await page.goto("/voice");
    await expect(page.getByTestId("connection-status").getByText("Connected", { exact: true })).toBeVisible({
      timeout: 15000,
    });

    // Unverified combination declines to guess and routes via CODEOWNERS
    await page
      .getByTestId("utterance-input")
      .fill("CockroachDB 24 kerberos_fips rotation FinBank pe milega?");
    await page.getByTestId("send-utterance-btn").click();
    await expect(page.getByTestId("voice-transcript")).toContainText(
      /verify nahi kar sakta/i
    );
    await expect(page.getByTestId("confirmation-card")).toBeVisible();
    await page.getByTestId("confirm-haan").click();
    await expect(page.getByTestId("voice-transcript")).toContainText(
      /RFE filed/i
    );

    const state = await (await request.get(`${MOCK_URL}/inspection/state`)).json();
    expect(state.rfe_tickets_count).toBe(1);

    // Save spoken field note -> approve as security_lead in Console
    await page
      .getByTestId("utterance-input")
      .fill("Field note: FinBank PG 16 TLS requires ca_bundle_pem flag.");
    await page.getByTestId("send-utterance-btn").click();
    await expect(page.getByTestId("voice-transcript")).toContainText(
      /Saved field note|save ho gaya/i
    );

    await page.goto("/console");
    await page.getByTestId("role-selector").selectOption("security_lead");
    const approveBtn = page.locator('[data-testid^="approve-review-"]').first();
    await expect(approveBtn).toBeVisible({ timeout: 10000 });
    await approveBtn.click();
    await expect(page.getByText(/Sutra uses this from now on/i)).toBeVisible();
  });

  test("E2E-04: Real OpenBao PR replay -> Drift Alert -> Fix Doc persists across reload", async ({
    page,
  }) => {
    await page.goto("/console");
    await page.getByTestId("role-selector").selectOption("core_dev");

    // openbao/openbao #1923 (valkey connection_url): labelled drift by a person.
    const select = page.getByTestId("real-pr-select");
    await expect(select).toBeVisible();
    const valkeySha = await select
      .locator("option", { hasText: "#1923" })
      .getAttribute("value");
    await select.selectOption(valkeySha!);
    await page.getByTestId("replay-real-pr-btn").click();
    await expect(page.getByTestId("replay-result")).toHaveAttribute("data-verdict", "caught");

    const card = page
      .locator('[data-testid^="drift-card-"]', { hasText: "valkey-connector" })
      .first();
    await expect(card).toBeVisible();
    // Replays are idempotent per commit, so the alert may already be fixed from a prior run.
    const fixBtn = card.locator('[data-testid^="fix-drift-"]');
    if (await fixBtn.count()) await fixBtn.click();

    await expect(page.getByText(/valkey-connector · doc_fixed/i).first()).toBeVisible();

    await page.reload();
    await page.getByTestId("role-selector").selectOption("core_dev");
    await expect(page.getByText(/valkey-connector · doc_fixed/i).first()).toBeVisible();
  });

  test("E2E-05: Role Provenance Switching hides/reveals OpenBao file:line", async ({
    page,
  }) => {
    await page.goto("/console");

    // Default support_engineer: Drift locked (403) and no scram.go:line
    await expect(page.getByTestId("drift-forbidden-banner")).toBeVisible();
    const supportFooter = await page
      .getByTestId("matrix-provenance-footer")
      .innerText();
    expect(supportFooter).toContain("You see release notes only");
    expect(supportFooter).not.toContain("scram.go:");

    // Switch to core_dev: scram.go:<line> revealed and Drift panel unlocked
    await page.getByTestId("role-selector").selectOption("core_dev");
    await expect(page.getByTestId("drift-forbidden-banner")).toBeHidden();
    await expect(page.getByTestId("matrix-provenance-footer")).toContainText(
      "scram.go:"
    );
  });

  test("E2E-06: Naive User Query + GitHub Repo Sync RBAC + Native GitHub PR Webhook", async ({
    page,
    request,
  }) => {
    await request.post(`${MOCK_URL}/inspection/reset`);

    await page.goto("/voice");
    await expect(page.getByTestId("connection-status").getByText("Connected", { exact: true })).toBeVisible({
      timeout: 15000,
    });

    // Naive user asks about an unsupported database ("QuantumDB") -> unverified + CODEOWNERS RFE
    await page
      .getByTestId("utterance-input")
      .fill("Kya OpenBao QuantumDB support karta hai?");
    await page.getByTestId("send-utterance-btn").click();
    await expect(page.getByTestId("voice-transcript")).toContainText(
      /verify nahi kar sakta/i
    );
    await expect(page.getByTestId("confirmation-card")).toBeVisible();
    await page.getByTestId("confirm-haan").click();
    await expect(page.getByTestId("voice-transcript")).toContainText(
      /RFE filed/i
    );

    const state = await (await request.get(`${MOCK_URL}/inspection/state`)).json();
    expect(state.rfe_tickets_count).toBe(1);

    // On /console, Support Engineer cannot sync repos or send webhooks
    await page.goto("/console");
    await expect(page.getByTestId("github-repo-sync-panel")).toBeVisible();
    await expect(page.getByTestId("repo-sync-locked-banner")).toBeVisible();
    await expect(page.getByTestId("sync-repo-btn")).toBeHidden();

    // Switch to Core Dev -> sync GitHub repo & send native GitHub pull_request webhook
    await page.getByTestId("role-selector").selectOption("core_dev");
    await expect(page.getByTestId("sync-repo-btn")).toBeVisible();
    await page.getByTestId("sync-repo-btn").click();
    await expect(page.getByText(/Synced openbao\/openbao/i)).toBeVisible({
      timeout: 15000,
    });

    await page.getByTestId("native-gh-pr-btn").click();
    await expect(
      page.getByText(/Checked made-up PR #\d+ against openbao\/openbao/i)
    ).toBeVisible();
    const oracleCard = page
      .locator('[data-testid^="drift-card-"]', { hasText: "oracle-connector" })
      .first();
    await expect(oracleCard).toBeVisible();
    await oracleCard.locator('[data-testid^="fix-drift-"]').click();
    await expect(
      page.getByText(/oracle-connector · doc_fixed/i).first()
    ).toBeVisible();
  });
});
