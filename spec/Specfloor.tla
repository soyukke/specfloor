---- MODULE Specfloor ----
EXTENDS Naturals
VARIABLES mode, phase, reason, job, trace, cpu, child, artifacts, server, monitor, enough, rendering
vars == <<mode, phase, reason, job, trace, cpu, child, artifacts, server, monitor, enough, rendering>>
MeasureOnly == mode \in {"measure", "measure-until-exit"}
Publishes == ~MeasureOnly
UntilExit == mode \in {"run-until-exit", "measure-until-exit", "ui"}
Successful == {"duration", "game-exit", "manual", "limit"}
Bundle == {"html", "requirements", "json"}
Init == /\ mode \in {"run", "run-until-exit", "measure", "measure-until-exit", "ui"}
        /\ phase = "start" /\ reason = "pending"
        /\ job = FALSE /\ trace = FALSE /\ cpu = FALSE
        /\ child = FALSE /\ artifacts = {}
        /\ server = (mode = "ui") /\ monitor = FALSE /\ enough = FALSE
        /\ rendering \in (IF UntilExit /\ mode # "ui" THEN {"required", "off"} ELSE {"required"})
Inspect == /\ Publishes /\ phase = "start"
           /\ phase' = "inspected"
           /\ UNCHANGED <<mode, reason, job, trace, cpu, child, artifacts, server, monitor, enough, rendering>>
OpenJob == /\ (Publishes /\ phase = "inspected") \/ (MeasureOnly /\ phase = "start")
           /\ phase' = "owned" /\ job' = TRUE
           /\ UNCHANGED <<mode, reason, trace, cpu, child, artifacts, server, monitor, enough, rendering>>
Launch == /\ phase = "owned"
          /\ phase' = "sampling" /\ child' = TRUE
          /\ monitor' = (mode = "ui")
          /\ trace' \in (IF Publishes \/ UntilExit THEN BOOLEAN ELSE {FALSE})
          /\ cpu' \in BOOLEAN
          /\ UNCHANGED <<mode, reason, job, artifacts, server, enough, rendering>>
Attach == /\ (MeasureOnly /\ phase = "start") \/ (mode \in {"run", "run-until-exit"} /\ phase = "inspected")
          /\ phase' = "sampling"
          /\ trace' \in (IF Publishes \/ UntilExit THEN BOOLEAN ELSE {FALSE})
          /\ UNCHANGED <<mode, reason, job, cpu, child, artifacts, server, monitor, enough, rendering>>
ObserveSamples == /\ phase = "sampling" /\ ~enough
                  /\ enough' = TRUE
                  /\ UNCHANGED <<mode, phase, reason, job, trace, cpu, child, artifacts, server, monitor, rendering>>
ObserveRendering == /\ phase = "sampling" /\ rendering = "required"
                    /\ rendering' = "observed"
                    /\ UNCHANGED <<mode, phase, reason, job, trace, cpu, child, artifacts, server, monitor, enough>>
CaptureOutcome(cause, gameEnded) == /\ phase = "sampling"
                         /\ phase' = "closing"
                         /\ reason' = (IF enough /\ (~UntilExit \/ rendering # "required") THEN cause ELSE "insufficient")
                         /\ child' = (IF gameEnded THEN FALSE ELSE child)
                         /\ UNCHANGED <<mode, job, trace, cpu, artifacts, server, monitor, enough, rendering>>
TimedEnd == /\ ~UntilExit /\ CaptureOutcome("duration", FALSE)
GameExit == /\ UntilExit /\ CaptureOutcome("game-exit", TRUE)
ManualFinish == /\ mode = "ui" /\ CaptureOutcome("manual", FALSE)
SafetyLimit == /\ UntilExit /\ CaptureOutcome("limit", FALSE)
CaptureEnd == TimedEnd \/ GameExit \/ ManualFinish \/ SafetyLimit
BeginCleanup == /\ phase \in {"start", "inspected", "owned", "sampling"}
                /\ phase' = "closing"
                /\ reason' \in {"failed", "cancelled", "crashed"}
                /\ UNCHANGED <<mode, job, trace, cpu, child, artifacts, server, monitor, enough, rendering>>
CloseJob == /\ phase = "closing" /\ job
            /\ job' = FALSE /\ cpu' = FALSE /\ child' = FALSE
            /\ UNCHANGED <<mode, phase, reason, trace, artifacts, server, monitor, enough, rendering>>
CloseTrace == /\ phase = "closing" /\ trace
              /\ trace' = FALSE
              /\ UNCHANGED <<mode, phase, reason, job, cpu, child, artifacts, server, monitor, enough, rendering>>
AfterCapture == /\ phase = "closing" /\ ~job /\ ~trace /\ ~monitor
                /\ phase' = (IF Publishes /\ reason \in Successful THEN "estimating" ELSE "finished")
                /\ UNCHANGED <<mode, reason, job, trace, cpu, child, artifacts, server, monitor, enough, rendering>>
Estimate == /\ phase = "estimating"
            /\ phase' = "exporting"
            /\ UNCHANGED <<mode, reason, job, trace, cpu, child, artifacts, server, monitor, enough, rendering>>
Export == /\ phase = "exporting"
          /\ \/ /\ artifacts' = Bundle /\ UNCHANGED reason
             \/ /\ artifacts' = {} /\ reason' = "failed"
          /\ phase' = "finished"
          /\ UNCHANGED <<mode, job, trace, cpu, child, server, monitor, enough, rendering>>
CloseMonitor == /\ phase = "closing" /\ monitor
                /\ monitor' = FALSE
                /\ UNCHANGED <<mode, phase, reason, job, trace, cpu, child, artifacts, server, enough, rendering>>
CloseServer == /\ phase = "finished"
               /\ server' = FALSE /\ phase' = "complete"
               /\ UNCHANGED <<mode, reason, job, trace, cpu, child, artifacts, monitor, enough, rendering>>
Terminal == phase = "complete"
Next == Inspect \/ OpenJob \/ Launch \/ Attach \/ ObserveSamples \/ ObserveRendering \/ CaptureEnd \/ BeginCleanup \/ CloseJob \/
        CloseTrace \/ CloseMonitor \/ AfterCapture \/ Estimate \/ Export \/ CloseServer \/ (Terminal /\ UNCHANGED vars)
Spec == /\ Init /\ [][Next]_vars
        /\ WF_vars(BeginCleanup \/ CaptureEnd) /\ WF_vars(CloseJob) /\ WF_vars(CloseTrace)
        /\ WF_vars(CloseMonitor) /\ WF_vars(CloseServer)
        /\ WF_vars(AfterCapture) /\ WF_vars(Estimate) /\ WF_vars(Export)
Scoped == (cpu \/ child) => job
Restored == phase \in {"estimating", "exporting", "finished", "complete"} => ~(job \/ trace \/ cpu \/ child \/ monitor)
Published == artifacts # {} => phase \in {"finished", "complete"} /\ Publishes /\ reason \in Successful /\ artifacts = Bundle
GuiScoped == (monitor => mode = "ui" /\ server) /\ (server => mode = "ui" /\ ~Terminal)
SamplesRequired == reason \in Successful => enough
RenderingRequired == (UntilExit /\ reason \in Successful) => (rendering = "observed" \/ (mode # "ui" /\ rendering = "off"))
EventuallyRestored == <>(Terminal /\ ~server)
====
