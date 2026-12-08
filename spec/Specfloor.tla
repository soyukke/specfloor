---- MODULE Specfloor ----
EXTENDS Naturals
VARIABLES mode, phase, reason, job, trace, cpu, child, artifacts, server, monitor
vars == <<mode, phase, reason, job, trace, cpu, child, artifacts, server, monitor>>
Publishes == mode \in {"run", "ui"}
Outcomes == {"done", "failed", "cancelled", "timeout", "crashed"}
Bundle == {"html", "requirements", "json"}
Init == /\ mode \in {"run", "measure", "ui"}
        /\ phase = "start" /\ reason = "pending"
        /\ job = FALSE /\ trace = FALSE /\ cpu = FALSE
        /\ child = FALSE /\ artifacts = {}
        /\ server = (mode = "ui") /\ monitor = FALSE
Inspect == /\ Publishes /\ phase = "start"
           /\ phase' = "inspected"
           /\ UNCHANGED <<mode, reason, job, trace, cpu, child, artifacts, server, monitor>>
OpenJob == /\ (Publishes /\ phase = "inspected") \/ (mode = "measure" /\ phase = "start")
           /\ phase' = "owned" /\ job' = TRUE
           /\ UNCHANGED <<mode, reason, trace, cpu, child, artifacts, server, monitor>>
Launch == /\ phase = "owned"
          /\ phase' = "sampling" /\ child' = TRUE
          /\ monitor' = (mode = "ui")
          /\ trace' \in (IF Publishes THEN BOOLEAN ELSE {FALSE})
          /\ cpu' \in BOOLEAN
          /\ UNCHANGED <<mode, reason, job, artifacts, server>>
Attach == /\ mode = "measure" /\ phase = "start"
          /\ phase' = "sampling"
          /\ UNCHANGED <<mode, reason, job, trace, cpu, child, artifacts, server, monitor>>
BeginCleanup == /\ phase \in {"start", "inspected", "owned", "sampling"}
                /\ phase' = "closing"
                /\ reason' \in (IF phase = "sampling" THEN Outcomes ELSE Outcomes \ {"done"})
                /\ UNCHANGED <<mode, job, trace, cpu, child, artifacts, server, monitor>>
CloseJob == /\ phase = "closing" /\ job
            /\ job' = FALSE /\ cpu' = FALSE /\ child' = FALSE
            /\ UNCHANGED <<mode, phase, reason, trace, artifacts, server, monitor>>
CloseTrace == /\ phase = "closing" /\ trace
              /\ trace' = FALSE
              /\ UNCHANGED <<mode, phase, reason, job, cpu, child, artifacts, server, monitor>>
AfterCapture == /\ phase = "closing" /\ ~job /\ ~trace /\ ~monitor
                /\ phase' = IF Publishes /\ reason = "done" THEN "estimating" ELSE "finished"
                /\ UNCHANGED <<mode, reason, job, trace, cpu, child, artifacts, server, monitor>>
Estimate == /\ phase = "estimating"
            /\ phase' = "exporting"
            /\ UNCHANGED <<mode, reason, job, trace, cpu, child, artifacts, server, monitor>>
Export == /\ phase = "exporting"
          /\ \/ /\ artifacts' = Bundle /\ reason' = "done"
             \/ /\ artifacts' = {} /\ reason' = "failed"
          /\ phase' = "finished"
          /\ UNCHANGED <<mode, job, trace, cpu, child, server, monitor>>
CloseMonitor == /\ phase = "closing" /\ monitor
                /\ monitor' = FALSE
                /\ UNCHANGED <<mode, phase, reason, job, trace, cpu, child, artifacts, server>>
CloseServer == /\ phase = "finished"
               /\ server' = FALSE /\ phase' = "complete"
               /\ UNCHANGED <<mode, reason, job, trace, cpu, child, artifacts, monitor>>
Terminal == phase = "complete"
Next == Inspect \/ OpenJob \/ Launch \/ Attach \/ BeginCleanup \/ CloseJob \/
        CloseTrace \/ CloseMonitor \/ AfterCapture \/ Estimate \/ Export \/ CloseServer \/ (Terminal /\ UNCHANGED vars)
Spec == /\ Init /\ [][Next]_vars
        /\ WF_vars(BeginCleanup) /\ WF_vars(CloseJob) /\ WF_vars(CloseTrace)
        /\ WF_vars(CloseMonitor) /\ WF_vars(CloseServer)
        /\ WF_vars(AfterCapture) /\ WF_vars(Estimate) /\ WF_vars(Export)
Scoped == (cpu => job /\ child) /\ (child => job)
Restored == phase \in {"estimating", "exporting", "finished", "complete"} => ~(job \/ trace \/ cpu \/ child \/ monitor)
Published == artifacts # {} => phase \in {"finished", "complete"} /\ Publishes /\ reason = "done" /\ artifacts = Bundle
GuiScoped == (monitor => mode = "ui" /\ server) /\ (server => mode = "ui" /\ ~Terminal)
EventuallyRestored == <>(Terminal /\ ~server)
====
