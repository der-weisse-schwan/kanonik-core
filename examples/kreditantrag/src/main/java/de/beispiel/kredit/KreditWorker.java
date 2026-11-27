package de.beispiel.kredit;

import io.camunda.client.annotation.JobWorker;
import io.camunda.client.api.response.ActivatedJob;
import java.util.Map;

/** Erfundenes Beispiel: Worker des Kreditantrags (Spring, Camunda 8). */
public class KreditWorker {

  private final Auskunftei auskunftei;

  public KreditWorker(Auskunftei auskunftei) {
    this.auskunftei = auskunftei;
  }

  @JobWorker(type = "credit-score")
  public Map<String, Object> creditScore(ActivatedJob job) {
    Map<String, Object> v = job.getVariablesAsMap();
    int score = auskunftei.score((String) v.get("kundeId"));
    return Map.of("creditScore", score, "antragBetrag", v.get("betrag"));
  }

  @JobWorker                                   // ohne type: Job-Typ ist der Methodenname
  public void rejectApplication(ActivatedJob job) {
    auskunftei.ablehnungMelden(job.getKey());
  }

  @JobWorker(type = "approve-application")
  public void approve(ActivatedJob job) {
    auskunftei.zusageMelden(job.getKey(), job.getVariable("zinssatz"));
  }

  @JobWorker(type = "notify-customer", enabled = false)    // abgeschaltet: der Prozess bliebe stehen
  public void notifyCustomer(ActivatedJob job) {
    auskunftei.benachrichtigen(job.getKey());
  }

  @JobWorker(type = "audit-log")                // Execution Listener am Prozess
  public void audit(ActivatedJob job) {
    auskunftei.protokollieren(job.getProcessInstanceKey());
  }
}
