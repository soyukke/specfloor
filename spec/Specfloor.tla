---- MODULE Specfloor ----
EXTENDS Naturals
VARIABLES mode, phase, reason, job, trace, cpu, child, artifacts
vars == <<mode, phase, reason, job, trace, cpu, child, artifacts>>
Outcomes == {"done", "failed", "cancelled", "timeout", "crashed"}
Bundle == {"html", "requirements", "json"}
Init == /\ mode \in {"run", "measure"}
        /\ phase = "start" /\ reason = "pending"
        /\ job = FALSE /\ trace = FALSE /\ cpu = FALSE
        /\ child = FALSE /\ artifacts = {}
Inspect == /\ mode = "run" /\ phase = "start"
           /\ phase' = "inspected"
           /\ UNCHANGED <<mode, reason, job, trace, cpu, child, artifacts>>
OpenJob == /\ (mode = "run" /\ phase = "inspected") \/ (mode = "measure" /\ phase = "start")
           /\ phase' = "owned" /\ job' = TRUE
           /\ UNCHANGED <<mode, reason, trace, cpu, child, artifacts>>
Launch == /\ phase = "owned"
          /\ phase' = "sampling" /\ child' = TRUE
          /\ trace' \in (IF mode = "run" THEN BOOLEAN ELSE {FALSE})
          /\ cpu' \in BOOLEAN
          /\ UNCHANGED <<mode, reason, job, artifacts>>
Attach == /\ mode = "measure" /\ phase = "start"
          /\ phase' = "sampling"
          /\ UNCHANGED <<mode, reason, job, trace, cpu, child, artifacts>>
BeginCleanup == /\ phase \in {"start", "inspected", "owned", "sampling"}
                /\ phase' = "closing"
                /\ reason' \in (IF phase = "sampling" THEN Outcomes ELSE Outcomes \ {"done"})
                /\ UNCHANGED <<mode, job, trace, cpu, child, artifacts>>
CloseJob == /\ phase = "closing" /\ job
            /\ job' = FALSE /\ cpu' = FALSE /\ child' = FALSE
            /\ UNCHANGED <<mode, phase, reason, trace, artifacts>>
CloseTrace == /\ phase = "closing" /\ trace
              /\ trace' = FALSE
              /\ UNCHANGED <<mode, phase, reason, job, cpu, child, artifacts>>
AfterCapture == /\ phase = "closing" /\ ~job /\ ~trace
                /\ phase' = IF mode = "run" /\ reason = "done" THEN "estimating" ELSE "complete"
                /\ UNCHANGED <<mode, reason, job, trace, cpu, child, artifacts>>
Estimate == /\ phase = "estimating"
            /\ phase' = "exporting"
            /\ UNCHANGED <<mode, reason, job, trace, cpu, child, artifacts>>
Export == /\ phase = "exporting"
          /\ \/ /\ artifacts' = Bundle /\ reason' = "done"
             \/ /\ artifacts' = {} /\ reason' = "failed"
          /\ phase' = "complete"
          /\ UNCHANGED <<mode, job, trace, cpu, child>>
Terminal == phase = "complete"
Next == Inspect \/ OpenJob \/ Launch \/ Attach \/ BeginCleanup \/ CloseJob \/
        CloseTrace \/ AfterCapture \/ Estimate \/ Export \/ (Terminal /\ UNCHANGED vars)
Spec == /\ Init /\ [][Next]_vars
        /\ WF_vars(BeginCleanup) /\ WF_vars(CloseJob) /\ WF_vars(CloseTrace)
        /\ WF_vars(AfterCapture) /\ WF_vars(Estimate) /\ WF_vars(Export)
Scoped == (cpu => job /\ child) /\ (child => job)
Restored == phase \in {"estimating", "exporting", "complete"} => ~(job \/ trace \/ cpu \/ child)
Published == artifacts # {} => Terminal /\ mode = "run" /\ reason = "done" /\ artifacts = Bundle
EventuallyRestored == <>Terminal
====
