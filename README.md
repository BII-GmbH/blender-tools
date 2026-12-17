# Blender Tools for BII Gmbh

This repo contains plugins, pipelines and equipment utilizing the popular [Blender](https://www.blender.org/) 3D modelling software.

For more information on the different tools, look for the respective README.md files.

## Plugins

Plugins are directly installed into Blender and add their functionality to the software. 
They can be downloaded in the release section of the repo or by zipping them.
[BII Import](plugins/bii_blender_import/README.md) and [BII IFC Importer](plugins/bii_blender_ifc/README.md) bundle native libraries. Use `scripts/build_extension.py` or their release workflows to build the ZIPs.

BII IFC Importer converts IFC models into editable meshes in Blender 5.2 and 5.3 on Windows x64, Linux x64 and Apple Silicon Macs. Run `python scripts/build_extension.py plugins/bii_blender_ifc` to build all three packages.

Each plugin has its own releases, tagged `<plugin>-v<version>` (for example `bii_blender_tools-v0.1.0`, `bii_blender_umgebung-v1.29.0`).
To release a plugin, raise `version` in its `blender_manifest.toml`, push to `main`, and run its workflow on `main` under Actions (Release BII Tools, Release BII Import, Release BII IFC Importer, Release BII Umgebung). The workflows refuse other branches.
The release notes list the commits that changed that plugin's folder since its previous release.

The release [all-plugins](https://github.com/BII-GmbH/blender-tools/releases/latest) always holds the latest version of every plugin: each release workflow replaces its plugin's zips there.
It is the release marked Latest, so `/releases/latest` leads to it. Pre-releases do not go into it.

BII Tools also has [equipment rigs](plugins/bii_blender_tools/equipment/README.md): it rigs a model with joints (revolute, prismatic, ball), previews the movements and exports it as a dProB scriptable equipment (`.dequip`). Its `rig_api` lets scripts and AI agents do the same through a Blender MCP server; the skill `skills/bii-equipment-rig` describes how (see [Skills for AI agents](#skills-for-ai-agents)).

## Working on this repo

Read [AGENTS.md](AGENTS.md) first: the rules for code, tests and what must not be published (the repo is public). CI checks every pull request (`.github/workflows/checks.yml`). In Claude Code, the skills `review` and `ship` in `.claude/skills/` review a change and take it to a pull request.

## Skills for AI agents

`skills/` holds skills in the [Agent Skills](https://agentskills.io) format: each folder has a `SKILL.md` that tells an agent how to do a task in Blender with the plugins. Claude Code and Codex both read them.

| Skill | Needs | Task |
| --- | --- | --- |
| `bii-equipment-rig` | BII Tools 0.2.0 or newer (Simbox, Geometry Nodes generators: 0.3.0) | Rig a model and export it as dProB equipment (`.dequip`) or a Simbox bundle |
| `bii-plan-placement` | BII Import 0.5.0 or newer, BII Umgebung 1.30.0 or newer | Import, place, crop and check plans |
| `bii-signal-placement` | BII Import 0.5.0 or newer, `DB_Signale.blend` of the BII asset library | Place configured DB signals from placed plans |
| `bii-kabelkanal-placement` | BII Import 0.5.0 or newer, `Kabelkanäle.blend` of the BII asset library | Build the cable troughs (Kabelkanäle) of Kabeltiefbau plans |

To use them:

1. Install the plugin the skill needs from the releases, into Blender's default extension repository (Preferences > Get Extensions > Install from Disk). The skills import it as `bl_ext.user_default.<plugin>`.
2. Set up a Blender MCP server, so the agent can run Python in Blender. The skills are written for Blender Lab's [blender_mcp](https://projects.blender.org/lab/blender_mcp) (tool `execute_blender_code`). Follow its README: install its add-on in Blender and add its server to your agent (Claude Code: `claude mcp add`; Codex: an `[mcp_servers.<name>]` entry in `~/.codex/config.toml`). Start Blender with the add-on running before you give the agent a task.
3. Make the skill folder visible to your agent, as a link (it follows your checkout) or a copy (it stays at that version):

   | Agent | For all projects | For one project |
   | --- | --- | --- |
   | Claude Code | `~/.claude/skills/<skill>` | `<project>/.claude/skills/<skill>` |
   | Codex | `~/.agents/skills/<skill>` (older versions: `~/.codex/skills/<skill>`) | `<project>/.agents/skills/<skill>` |

   Windows (a junction needs no admin rights):

   ```powershell
   New-Item -ItemType Junction -Path $HOME\.claude\skills\bii-equipment-rig -Target <repo>\skills\bii-equipment-rig
   ```

   macOS and Linux:

   ```sh
   ln -s <repo>/skills/bii-equipment-rig ~/.claude/skills/bii-equipment-rig
   ```

4. Start a new agent session and ask in your own words, for example "Rig the crane in C:\models\crane.blend for dProB and export it". The agent loads the skill from its description.

The skills open, change and save files in the Blender the MCP is connected to. Give the agent a copy of a file you do not want changed, or tell it to save under a new name.

## Pipelines

Pipelines automate workflows that a) take time and b) are tedious.
They run Blender in the background on a separate thread.

## Equipment

Equipment are configurable geometry, that use geomtry nodes. 
They can resemble cranes, vehicles or other construction site elements, that can differ in dimensions.
