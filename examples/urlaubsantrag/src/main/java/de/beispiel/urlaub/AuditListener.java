package de.beispiel.urlaub;

import org.camunda.bpm.engine.delegate.DelegateExecution;
import org.camunda.bpm.engine.delegate.ExecutionListener;

/** Erfundenes Beispiel: protokolliert den Start jeder Instanz. */
public class AuditListener implements ExecutionListener {

    @Override
    public void notify(DelegateExecution execution) {
        execution.setVariable("gestartetUm", System.currentTimeMillis());
    }
}
