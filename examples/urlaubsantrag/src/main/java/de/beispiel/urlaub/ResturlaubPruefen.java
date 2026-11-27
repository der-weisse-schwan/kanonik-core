package de.beispiel.urlaub;

import org.camunda.bpm.engine.delegate.DelegateExecution;
import org.camunda.bpm.engine.delegate.JavaDelegate;
import org.springframework.stereotype.Component;

/** Erfundenes Beispiel: prüft, ob noch genug Urlaub übrig ist. */
@Component("resturlaubPruefen")
public class ResturlaubPruefen implements JavaDelegate {

    @Override
    public void execute(DelegateExecution execution) {
        String mitarbeiter = (String) execution.getVariable("mitarbeiterID");
        Integer tage = (Integer) execution.getVariable("tage");
        execution.setVariable("genug", tage != null && tage <= resturlaub(mitarbeiter));
    }

    private int resturlaub(String mitarbeiter) {
        return mitarbeiter == null ? 0 : 30;
    }
}
