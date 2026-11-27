// Erfundenes Beispiel: Archiv-Worker in Go (eigener Dienst).
package main

const jobTyp = "archive-application"

func main() {
	client := neuerClient()
	worker := client.NewJobWorker().JobType(jobTyp).Handler(archivieren).Open()
	defer worker.Close()
}
