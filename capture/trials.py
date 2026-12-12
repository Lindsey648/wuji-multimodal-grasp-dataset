"""Trial protocol: the four recorded tasks, their OakInk-style labels and the instruction shown to the subject.

object_id values are local ids (not OakInk objects); intent_id follows OakInk:
0001 use, 0002 hold, 0003 liftup, 0004 handover.
"""
ORDER = ["tube_pinch", "tube_placement", "alcohol_lamp_open", "cap_pinch"]

TRIALS = {
    "tube_pinch": dict(object_id="TUB001", object_name="test tube", intent_id="0002", intent="hold",
                       action="grasp the test tube with the index and middle fingers"),
    "tube_placement": dict(object_id="TUB001", object_name="test tube", intent_id="0001", intent="use",
                           secondary_object=dict(object_id="RCK001", object_name="test-tube rack"),
                           action="place the test tube into the rack"),
    "alcohol_lamp_open": dict(object_id="LMP001", object_name="alcohol lamp", intent_id="0001", intent="use",
                              action="remove the alcohol lamp cap"),
    "cap_pinch": dict(object_id="CAP001", object_name="alcohol lamp cap", intent_id="0002", intent="hold",
                      action="grasp the alcohol lamp cap with the index and middle fingers"),
}

DESC = {
    "tube_pinch": "grasp the TEST TUBE with your INDEX and MIDDLE fingers",
    "tube_placement": "place the TEST TUBE into the RACK",
    "alcohol_lamp_open": "remove the CAP of the ALCOHOL LAMP",
    "cap_pinch": "grasp the ALCOHOL LAMP CAP with your INDEX and MIDDLE fingers",
}
