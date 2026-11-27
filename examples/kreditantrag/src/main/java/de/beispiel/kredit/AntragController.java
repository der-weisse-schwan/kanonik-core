package de.beispiel.kredit;

import io.camunda.client.CamundaClient;
import java.util.Map;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;

/** Erfundenes Beispiel: Antrag starten (Prozess-ID über eine lokale Konstante). */
public class AntragController {

  private final CamundaClient client;

  public AntragController(CamundaClient client) {
    this.client = client;
  }

  @PostMapping("/api/kreditantrag")
  public void stellen(@RequestBody Map<String, Object> antrag) {
    final String prozess = "kreditantrag";
    client.newCreateInstanceCommand().bpmnProcessId(prozess).latestVersion().variables(antrag).send();
  }
}
