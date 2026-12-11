"""dProB's built-in Crane equipment type, implemented on top of a generated IK capability.

When a rig has a crane hook (an attachment point with an IK capability, set on the rig root), the
export adds the Crane type's three capabilities:

- Move Arm: a wrapper that makes the global Destination relative to the equipment (Relative To
  its current pose) and invokes the hook's IK capability with it (orientation weight 0.001 as in
  dProB's crane). The hook's frame has the equipment's axes at rest (rig_api.align_to_equipment),
  so the rotations Lift and Deliver pass, with dProB's up as up, are ones the hook can take: it
  turns about up (hook swivel or slewing) to the cargo's rotation. It always passes a Max
  Distance (the hook's own, else 0.5 m), so the IK capability aborts when the hook would miss
  the Destination: Lift then attaches no cargo out of reach and Deliver detaches none in the air.
- Lift and Deliver: dProB's own implementations from a sample crane (sample_graphs.py), with
  their attachment point replaced by the hook. They attach and
  detach the cargo and move the arm by invoking the Crane's Move Arm, so they use the wrapper.
  Lift without a hook offset puts the hook above the cargo turned like the cargo (the sample
  used identity), so Deliver later turns the cargo as asked and Move Arm keeps the hook's heading.

Feedback graphs, which dProB runs while the user edits the inputs in the planner (older versions
ignore them): Lift and Deliver keep their checks (Report Error instead of Abort) and invoke Move
Arm, whose feedback graph invokes the hook's capability, so its feedback graph shows the crane as
a transparent copy at the computed pose (red when the hook misses the Destination). Move Arm also
shows the carried cargo (Current Cargo) where it hangs at the Destination: Deliver's cargo lands at
Deliver's Destination. The cargo stands at the Destination, not where the hook really ends up,
since only the IK capability's own feedback graph knows that pose.

Lift and Deliver keep the cargo in two equipment state variables, "Current Cargo" and
"Current Cargo Hook Offset"; the export adds them (same ids as in dProB's samples).
"""

import uuid

from . import ik_capability, sample_graphs

CRANE_TYPE = {"Identifier": {"Id": "Crane"}, "$case": "BuiltIn"}
MOVE_ARM, LIFT, DELIVER = sample_graphs.MOVE_ARM, sample_graphs.LIFT, sample_graphs.DELIVER
# the Crane type's Move Arm signature (built in): inputs Self, Destination (GlobalPose), Duration;
# output Processes
MOVE_ARM_OUTPUT = sample_graphs.PROCESSES_OUTPUT
PROCESSES_KEY = "BII.ScriptableEquipment.EquipmentTypes.Crane.Processes"
CRANE_ORIENTATION_WEIGHT = 0.001
# meters: Move Arm's Max Distance when the hook's IK capability has none. Simbox's high-rise kit
# refuses a crane move that misses by more than this too
CRANE_MAX_DISTANCE = 0.5

def _port(name):
    return ik_capability.port(name)


def move_arm_wrapper(equipment_id, capability):
    """Move Arm: the Destination relative to the equipment's current pose, then the IK
    capability with it, orientation weight 0.001 as dProB's own crane. A capability with Global
    Destination gets the Destination as it is (it makes it relative itself)."""
    sig = capability["Signature"]
    cap_id = sig["Id"]["Guid"]
    ns = uuid.uuid5(uuid.UUID(cap_id), "crane move arm")
    nid = lambda name: str(uuid.uuid5(ns, name))
    start, end = nid("start"), nid("end")
    call, rel, pose, dur = nid("invoke"), nid("relative to"), nid("current pose"), nid("duration")
    inputs = {(i["Name"].get("Text") or "Self"): i for i in sig["Inputs"]}
    out_id = sig["Outputs"][0]["Id"]["Guid"]
    self_in, dest_in, dur_in = _port("Self"), _port("Destination"), _port("Duration")
    is_global = inputs["Destination"]["Type"] == ik_capability.atomic("GlobalPose")
    link = lambda a, ap, b, bp: {"FromNode": {"Guid": a}, "OutputSlotId": {"Guid": ap},
                                 "ToNode": {"Guid": b}, "InputSlotId": {"Guid": bp}}
    data = [
        link(start, self_in, call, inputs["Self"]["Id"]["Guid"]),
        link(dur, ik_capability.port("Value"), call, inputs["Duration"]["Id"]["Guid"]),
        link(call, out_id, end, MOVE_ARM_OUTPUT),
    ]
    if is_global:
        data.append(link(start, dest_in, call, inputs["Destination"]["Id"]["Guid"]))
    else:
        data += [
            link(start, self_in, pose, _port("Subject")),
            link(pose, _port("Pose"), rel, _port("Reference")),
            link(start, dest_in, rel, _port("Global")),
            link(rel, _port("Local"), call, inputs["Destination"]["Id"]["Guid"]),
        ]
    # the IK settings as in Blender (the capability's defaults), with the orientation weight of
    # dProB's own crane (0.001): the position counts far more than the rotation. Not 0: the small
    # weight turns the hook to the cargo's heading and keeps it level within each IK pass, so the
    # pitch reversal loop converges
    # Max Distance always: the hook's own limit, else CRANE_MAX_DISTANCE. Lift attaches the cargo
    # where the hook is after Move Arm, so the capability must abort when the hook misses it
    def value(i):
        name = i["Name"].get("Text")
        if name == "Orientation Weight":
            return {"Value": CRANE_ORIENTATION_WEIGHT, "$case": "Double"}
        if name == ik_capability.MAX_DISTANCE and i.get("DefaultValue") is None:
            return ik_capability.unit_value("PRISMATIC", CRANE_MAX_DISTANCE)
        return i["DefaultValue"]

    fixed = [{"Node": {"Guid": call}, "InputSlotId": {"Guid": i["Id"]["Guid"]}, "Value": value(i)}
             for i in sig["Inputs"]
             if i.get("DefaultValue") is not None or i["Name"].get("Text") == ik_capability.MAX_DISTANCE]
    meta = lambda n, x, y: {"Node": {"Guid": n}, "Description": None, "Xpos": 32.0 * x, "Ypos": 32.0 * y}
    nodes = [{"Collection": {"EquipmentId": equipment_id, "$case": "Custom"}, "CapabilityId": {"Guid": cap_id},
              "Id": {"Guid": call}, "$case": "CapabilityInvocation"},
             {"InputSlotId": {"Guid": dur_in}, "DisplayName": "Duration", "FromOuterContext": False,
              "IsOptional": False, "Id": {"Guid": dur}, "$case": "InputGetter"}]
    # positions in cells as the user arranged them in dProB; a getter's x is its right edge
    metadata = [meta(start, 0, 4), meta(call, 30, 4), meta(dur, 29, 8), meta(end, 43, 4)]
    if not is_global:
        nodes += [
            {"Node": {"Id": {"Guid": rel}, "TGlobal": ik_capability.atomic("GlobalPose"),
                      "TLocal": ik_capability.atomic("LocalPose"), "$case": "RelativeToNode"}, "$case": "AtomicNode"},
            {"Node": {"Id": {"Guid": pose}, "$case": "ReadCurrentPoseNode"}, "$case": "AtomicNode"},
        ]
        metadata += [meta(pose, 9, 8), meta(rel, 18, 6)]
    graph = {
        "Outputs": [{"Id": {"Guid": MOVE_ARM_OUTPUT}, "Name": {"LocalizationKey": PROCESSES_KEY, "$case": "Localized"},
                     "Type": ik_capability.LIST_PROCESS, "Description": None, "IsOptional": False}],
        "LocalVariables": [],
        "Nodes": nodes,
        "Frames": [],
        "FirstNodeId": {"Guid": start},
        "ExecutionConnections": [
            {"FromNode": {"Guid": start}, "SuccessionSlotId": {"Guid": ik_capability.SUCCESSOR}, "ToNode": {"Guid": call}},
            {"FromNode": {"Guid": call}, "SuccessionSlotId": {"Guid": ik_capability.SUCCESSOR}, "ToNode": {"Guid": end}},
        ],
        "DataConnections": data,
        "FixedInputs": fixed,
        "EditorMetadata": metadata,
        "InputPortTypeConstraints": [],
        "OutputPortTypeConstraints": [],
        "InvalidExecutionConnections": [],
        "InvalidDataConnections": [],
        "ViewportData": {"PanX": 0.0, "PanY": 0.0, "Zoom": 1.0},
        "OutputSections": [],
        "VariableSections": [],
    }
    return {"CapabilityId": {"Guid": MOVE_ARM},
            "Implementation": {"EndNodeIds": [{"Guid": end}], "GraphData": graph, "LocalFunctions": [],
                               "IndicatorData": [], "ShowInButtonWheel": True}}


def move_arm_feedback(move_arm):
    """Move Arm's feedback graph: the invocation (the hook capability's preview), then the carried
    cargo, if any, at the Destination with its offset to the hook."""
    fb = sample_graphs.feedback_graph(move_arm["Implementation"], "move arm")
    graph = fb["GraphData"]
    end = fb["EndNodeIds"][0]["Guid"]
    to_end = next(c for c in graph["ExecutionConnections"] if c["ToNode"]["Guid"] == end)
    graph["ExecutionConnections"].remove(to_end)
    g = sample_graphs._Graph("move arm cargo")
    g.ids.update(call=to_end["FromNode"]["Guid"], end=end)
    g.var_get("cargo", 44 * 32, 10 * 32, sample_graphs.CARGO)
    g.add("has cargo", 50 * 32, 10 * 32, "HasValueNode", T=sample_graphs.A("Subject"))
    g.add("branch", 54 * 32, 4 * 32, "BranchNode")
    g.var_get("offset", 52 * 32, 14 * 32, sample_graphs.CARGO_HOOK_OFFSET)
    g.input("destination", 52 * 32, 16 * 32, "Destination")
    g.add("place", 58 * 32, 14 * 32, "MakeGlobalNode", TLocal=sample_graphs.A("LocalPose"),
          TGlobal=sample_graphs.A("GlobalPose"))
    g.add("create", 58 * 32, 10 * 32, "CreatePreview")
    g.add("pose", 62 * 32, 10 * 32, "SetPreviewPose")
    g.add("show", 66 * 32, 4 * 32, "ShowPreview")
    g.then("call", "branch")
    g.then("branch", "show", "Then")
    g.then("branch", "end", sample_graphs.BRANCH_FALSE)
    g.then("show", "end")
    g.link("cargo", "Value", "has cargo", "Input")
    g.link("has cargo", "HasValue", "branch", "Condition")
    g.link("offset", "Value", "place", "Local")
    g.link("destination", "Value", "place", "Parent")
    g.link("cargo", "Value", "create", "Subject")
    g.link("create", "Preview", "pose", "Preview")
    g.link("place", "Global", "pose", "Pose")
    g.link("pose", "Result", "show", "Preview")
    graph["Nodes"] += g.nodes
    graph["EditorMetadata"] = [m for m in graph["EditorMetadata"] if m["Node"]["Guid"] != end] + g.meta + [
        {"Node": {"Guid": end}, "Description": None, "Xpos": 70.0 * 32, "Ypos": 4.0 * 32}]
    graph["ExecutionConnections"] += g.exec
    graph["DataConnections"] += g.data
    return fb


def apply(model, equipment_id, hook_element_id, hook_name, capability):
    """Adds the Crane type (Move Arm wrapper, Lift, Deliver, each with a feedback graph) and its
    state variables to a model.json dict. capability: the hook's generated IK capability. Returns
    the names of the state variables."""
    move_arm = move_arm_wrapper(equipment_id, capability)
    move_arm["Implementation"]["FeedbackGraph"] = move_arm_feedback(move_arm)
    lift = sample_graphs.lift(ik_capability.attachment_point_id(hook_element_id), hook_name)
    deliver = sample_graphs.deliver()
    for impl, name in ((lift, "lift"), (deliver, "deliver")):
        impl["Implementation"]["FeedbackGraph"] = sample_graphs.feedback_graph(impl["Implementation"], name)
    crane = {"EquipmentType": CRANE_TYPE, "Implementations": [move_arm, lift, deliver]}
    model["EquipmentTypeImplementations"] = [crane]
    model["StateVariables"] = sample_graphs.state_variables()
    return [v["Name"] for v in model["StateVariables"]]
