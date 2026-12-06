# opsi Panel Onboarding Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Give new opsi server operators a concise bilingual project overview and one clear path from cloning the repository to building their first Notepad++ package on the opsi server.

**Architecture:** Keep `README.md` as a landing page, create a compact first-package guide for the end-to-end user path, and move the existing in-depth architecture and test material into a contributor-oriented reference. Preserve `docs/pakete-erstellen.md` as the detailed operational guide and link to its relevant sections for deeper setup instructions.

**Tech Stack:** Markdown, Mermaid; no runtime or dependency changes.

**Spec:** `docs/superpowers/specs/2026-12-06-opsi-panel-onboarding-design.md`

## Global Constraints

- The root README remains a compact project landing page in German and English.
- The audience is opsi server operators who are new to the opsi Panel.
- The defined first success is a Notepad++ package built on the opsi server, not deployment to or testing on a client.
- The existing packaging guide remains the detailed reference.
- Relevant architecture and test information is moved out of the landing page, not discarded.
- Use a Mermaid workflow diagram; do not add screenshots.
- Do not change runtime code, package behavior, or prerequisites.

## Review Focus

- **Fresh clone without `products/` or local configuration:** instructions must not assume these already exist. Verify the setup steps against the fresh-clone instructions in `docs/pakete-erstellen.md`.
- **Workstation/server requirements:** Python, Windows, Ubuntu, opsi and build-tool requirements must match the existing guide. Compare every listed requirement with its requirements section.
- **Meaning of “first package”:** do not imply that building also deploys to the depot or tests on a client. Check the workflow wording and diagram against the build/deploy sections.
- **German and English entry paths:** both languages must lead to the same quickstart and technical references. Check both README sections and the documentation index.
- **Moved technical references and navigation:** relative links and anchors must still resolve after content moves. Review all links in changed Markdown files and run `git diff --check`.

---

### Task 1: Move technical material into the contributor reference

**Files:**
- Create: `docs/entwicklung.md`
- Source: `README.md`

**Interfaces:**
- Consumes: the existing English and German technical sections of `README.md`.
- Produces: a bilingual technical reference containing the repository layout, execution flow, package lifecycle and design rationale, tests, special package types, and scope boundaries.

- [ ] **Step 1: Create `docs/entwicklung.md` by moving the detailed English and German reference sections from `README.md`**

  Preserve the substance of the existing sections: “Ground rules”, “Repository layout”, “What runs where”, “What a package does on the client”, “Adding a new installer type”, “Why some things are done the way they are”, “Tests”, “Packages without an uninstall entry”, and “Deliberately out of scope”. Keep code samples and test command details. Adjust relative links for the new file location; do not rewrite product behavior or claims.

- [ ] **Step 2: Verify migrated content and links**

  Compare the moved sections in both languages with the source README. Check that internal links now point to the correct paths from `docs/entwicklung.md`, and run `git diff --check`.

  Expected: the technical reference preserves the source material without broken relative links or whitespace errors.

---

### Task 2: Write the first-package quickstart

**Files:**
- Create: `docs/erste-schritte.md`
- Reference: `docs/pakete-erstellen.md`
- Reference: `examples/README.md`

**Interfaces:**
- Consumes: requirements and setup details from `docs/pakete-erstellen.md`; the Notepad++ “Neues Paket anlegen” workflow and `Alles ausführen` build sequence.
- Produces: a bilingual, compact path for a fresh user from clone and setup to a built Notepad++ package, with deep links to the full guide for detailed SSH/configuration instructions and exceptions.

- [ ] **Step 1: Write a short German and English prerequisite checklist**

  Include the Windows workstation and Python/tkinter, OpenSSH, and the Ubuntu 24.04 opsi 4.3 server with its required build tools. Keep these values aligned with section 1 of `docs/pakete-erstellen.md`; do not invent additional requirements.

- [ ] **Step 2: Explain the minimum setup and link directly to the detailed setup sections**

  Give a direct sequence for cloning, preparing local configuration and SSH access, and opening `opsi_panel.pyw`. Link to the exact relevant anchors in `docs/pakete-erstellen.md` for key creation, configuration, server authorization, and connection testing rather than duplicating their detailed instructions.

- [ ] **Step 3: Describe the Notepad++ first-build path and add a Mermaid diagram**

  Explain using *Neues Paket anlegen* with the Notepad++ MSI, reviewing the generated product data, and running *Alles ausführen* through *Paket bauen*. State that the server build is the milestone; depot deployment and client testing are later, optional steps. Show the Windows panel → upload → opsi server → built package flow in a simple Mermaid diagram.

- [ ] **Step 4: Verify the steps against the detailed guide**

  Check all commands, menu labels, requirements, and anchors against `docs/pakete-erstellen.md` and `examples/README.md`. Confirm the German and English paths describe the same outcome, and run `git diff --check`.

  Expected: a new operator can follow the compact path without needing unrelated topic documents; exact SSH and configuration details are one-click links away.

---

### Task 3: Replace the README with the landing page and update navigation

**Files:**
- Modify: `README.md`
- Modify: `docs/README.md`
- Reference: `docs/erste-schritte.md`
- Reference: `docs/entwicklung.md`

**Interfaces:**
- Consumes: the quickstart and technical reference created in Tasks 1 and 2.
- Produces: a compact bilingual README that explains the project’s value and directs new operators to the first-build path, plus updated documentation navigation.

- [ ] **Step 1: Rewrite both README language sections as a concise landing page**

  Retain a brief project description and status, who the tool is for, its principal benefit, high-level prerequisites, and a prominent first-build link. Keep license information. Remove the detailed technical sections migrated in Task 1 and avoid reproducing the quickstart; link to `docs/erste-schritte.md` and `docs/entwicklung.md`.

- [ ] **Step 2: Update the documentation index**

  Add direct German and English links for the first-package quickstart and the contributor technical reference. Keep the existing links to the full packaging guide and topic documents.

- [ ] **Step 3: Check the complete documentation path**

  Verify all changed relative links and anchors, confirm the README no longer contains the exhaustive test matrix or architecture tables, check that both languages expose the same destinations, and run `git diff --check`.

  Expected: a new visitor can understand the tool and reach the Notepad++ server-build steps directly; contributors can still find the moved technical and test material.
