package de.beispiel.urlaub;

import org.camunda.bpm.engine.delegate.DelegateExecution;
import org.camunda.bpm.engine.delegate.JavaDelegate;

/** Erfundenes Beispiel: schreibt der Vertretung eine Nachricht. */
public class VertretungBenachrichtigen implements JavaDelegate {

    @Override
    public void execute(DelegateExecution execution) {
        String mitarbeiter = (String) execution.getVariable("mitarbeiterId");
        execution.setVariable("vertretungInformiert", mitarbeiter != null);
    }
}
