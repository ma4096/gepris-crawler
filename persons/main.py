import lxml.html
import requests
from lxml.cssselect import CSSSelector
import os
import pymongo
import re

"""This script loads person details for "applicants"

Applicants are found in currently 78% of GEPRIS registered projects.
Provide a subset of disciplines (in MongoDB gepris.projects in the "disciplines" field) as a line-by-line text file. All persons that are mentioned in projects that match any of the mentioned disciplines will be crawled.

"""

class PersonParser:

    def __init__(self, cache="person-pages"):
        self.detailsSelector = CSSSelector('span.name + span') # the field after the name span contains the contents
        self.cache = False if not cache else cache

    def getCachePath(self, partial_url):
        return os.path.join(self.cache, partial_url.replace("/", "_")) + ".html"

    def cleanSelection(self, element):
        lines = []
        for t in element.itertext():
            s = t.strip()
            if s != "":
                lines.append(s)
        return lines

    def getDataFromURL(self, partial_url):

        read_from_cache = False
        path = ""
        if self.cache:
            path = self.getCachePath(partial_url)
            if os.path.exists(path):
                read_from_cache = True

        if read_from_cache:
            print("Reading from cache:", path)
            with open(path, "r") as file:
                page = "".join(file.readlines()).replace("\n", " ")
        else:
            print("Loading from URL:", path)
            page = requests.get("https://gepris.dfg.de" + partial_url).text
            if self.cache:
                with open(path, "w") as file:
                    file.writelines(page.strip())

        html = lxml.html.fromstring(page)

        details = self.detailsSelector(html)
        
        if len(details) == 0:
            return [], None, None
        address = self.cleanSelection(details[0])
        if len(details) > 1:
            orcid = self.cleanSelection(details[1])
        else:
            orcid = None

        association = address[0]

        return address, orcid, association


def clean_association(a):
    if a is None:
        return None
    reg = r"\s*\(.*?\)\s*"
    return re.sub(reg, "", a)

if __name__=="__main__":

    mongodb = os.getenv("MONGODB_HOST")
    if mongodb is None:
        mongodb = "mongodb://localhost:27017/"

    selected_disciplines_list = os.getenv("SELECTED_DISCIPLINES")
    if selected_disciplines_list is None:
        print("SELECTED_DISCIPLINES is not set (text file with list of disciplines to crawl the persons for).")
        exit()

    mongodb_client = pymongo.MongoClient()
    gepris = mongodb_client["gepris"]
    projects = gepris["projects"]
    persons = gepris["persons-test"]

    # load all selected disciplines
    eng_disciplines = []
    with open(selected_disciplines_list, "r") as file:
        eng_disciplines = file.readlines()
    for i, dis in enumerate(eng_disciplines):
        eng_disciplines[i] = dis.strip()

    # select all projects that match the disciplines from the DB
    query = {"disciplines": {"$in": eng_disciplines}}
    engineering_projects = projects.find(query)

    # Map the name of an applicant to their ID
    name_id_map = {}

    missing_applicants = []
    for x in engineering_projects:
        if "applicants" not in x.keys():
            #print("Project without applicants:", x["identifier"])
            missing_applicants.append(x["identifier"])
            continue
        for name, idlink in zip(x["applicants"], x["applicantsID"]):
            name_id_map[name] = idlink
            

    print("Persons found that will get crawled:", len(name_id_map))
    print("Projects without found applicants:", len(missing_applicants), "out of", len(name_id_map) + len(missing_applicants))
    if len(missing_applicants) > 0:
        print("Sample of projects without applicants:")
        for m in missing_applicants[:min(len(missing_applicants), 10)]:
            print(m)
    answer = input("Continue to crawl? (y/n): ")
    #print(answer)
    if answer != "y":
        print("Exiting...")
        exit()

    person_collection = []
    pp = PersonParser()
    i = 0
    amount = len(name_id_map)
    for key, val in name_id_map.items():
        # get project information
        # disciplines for each project the person applied with
        # "[project id]": ["[discipline1]", "[discipline2]"]
        res = projects.find({"applicants": key, "disciplines": {"$in": eng_disciplines}})
        
        personal_projects = {}
        for project in res:
            personal_projects[project["identifier"]] = project["disciplines"]

        # get personal information
        address, orcid, association = pp.getDataFromURL(val)

        association = clean_association(association)

        person_collection.append({
            "name": key,
            "address": address,
            "orcid": orcid,
            "association": association,
            "projects": personal_projects
        })
        i += 1
        print(f"{i} / {amount}")
        if i % 100 == 2:
            print(f"Adding {len(person_collection)} to the DB...")
            persons.insert_many(person_collection)  
        person_collection = []


    persons.insert_many(person_collection)