package de.beispiel.urlaub;

import org.camunda.bpm.engine.delegate.DelegateExecution;
import org.springframework.stereotype.Component;

/** Erfundenes Beispiel: trägt genehmigten Urlaub in den Teamkalender ein. */
@Component("kalender")
public class Kalender {

    public void eintragen(DelegateExecution execution) {
        Integer tage = (Integer) execution.getVariable("tage");
        execution.setVariable("eingetragen", tage != null && tage > 0);
    }
}
