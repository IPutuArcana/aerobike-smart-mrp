# Fills the table of contents in Microsoft Word and saves a PDF next to the .docx.
# Usage (from the project root): powershell -File docs\report\finish_in_word.ps1
$docx = (Resolve-Path "docs\Aerobike_Final_Report.docx").Path
$pdf = [IO.Path]::ChangeExtension($docx, ".pdf")
$word = New-Object -ComObject Word.Application
$word.Visible = $false
try {
    $doc = $word.Documents.Open($docx)
    foreach ($toc in $doc.TablesOfContents) { $toc.Update() }
    $doc.Fields.Update() | Out-Null
    $doc.Save()
    $doc.ExportAsFixedFormat($pdf, 17)
    "pages=$($doc.ComputeStatistics(2))"
    $doc.Close()
} finally {
    $word.Quit()
}
"written $pdf"
